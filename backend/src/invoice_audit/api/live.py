"""Live updates: one database listener per API process, many browsers."""

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Any

import psycopg
import structlog
from psycopg.rows import dict_row

log = structlog.get_logger()
_QUEUE_LIMIT = 200


@dataclass(frozen=True, slots=True)
class LiveEvent:
    id: int
    invoice_id: str
    kind: str
    data: dict[str, Any]


_COLUMNS = "select id, invoice_id::text, kind, data from events"


class EventHub:
    """Copies each committed event to every connected browser.

    Events are hints to load something again, not the data itself. So a browser that is too slow is
    told to reload ("resync") instead of being sent everything it missed.
    """

    def __init__(self, url: str) -> None:
        self._url = url
        self._queues: set[asyncio.Queue[LiveEvent | None]] = set()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _listen(self) -> None:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._url, autocommit=True, row_factory=dict_row
                ) as connection:
                    await connection.execute("listen events")
                    self._publish(None)  # something may have been missed while disconnected
                    async for notice in connection.notifies():
                        await self._forward(int(notice.payload))
            except (psycopg.Error, OSError) as error:
                log.warning("event listener lost the database", error=type(error).__name__)
                await asyncio.sleep(1)

    async def _forward(self, event_id: int) -> None:
        # A separate connection, because the listening one is busy with its generator.
        async with await psycopg.AsyncConnection.connect(self._url, row_factory=dict_row) as reader:
            cursor = await reader.execute(f"{_COLUMNS} where id = %s", [event_id])
            row = await cursor.fetchone()
        if row is not None:
            self._publish(LiveEvent(**row))

    def _publish(self, event: LiveEvent | None) -> None:
        for queue in self._queues:
            if queue.full():
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(event)

    @contextlib.contextmanager
    def subscribe(self) -> Any:
        queue: asyncio.Queue[LiveEvent | None] = asyncio.Queue(_QUEUE_LIMIT)
        self._queues.add(queue)
        try:
            yield queue
        finally:
            self._queues.discard(queue)

    async def since(self, event_id: int, limit: int = 200) -> list[LiveEvent]:
        async with await psycopg.AsyncConnection.connect(self._url, row_factory=dict_row) as reader:
            cursor = await reader.execute(
                f"{_COLUMNS} where id > %s order by id limit %s", [event_id, limit]
            )
            return [LiveEvent(**row) for row in await cursor.fetchall()]
