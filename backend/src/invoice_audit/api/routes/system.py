"""Live events, evaluation reports, health and metrics."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, generate_latest
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import text

from invoice_audit.api.deps import CurrentUser, State
from invoice_audit.api.live import EventHub, LiveEvent
from invoice_audit.api.schemas import EvaluationReport, Health
from invoice_audit.db.session import Sessions
from invoice_audit.workflow.jobs import queue_depths

router = APIRouter()
_STREAM_SECONDS = 15 * 60  # then the browser reconnects and its session is checked again


def _message(event: LiveEvent | None) -> ServerSentEvent:
    if event is None:
        return ServerSentEvent(event="resync", data={})
    return ServerSentEvent(
        event=event.kind, id=str(event.id), data={"invoice_id": event.invoice_id, **event.data}
    )


@router.get("/api/events", response_class=EventSourceResponse, tags=["events"])
async def events(
    request: Request,
    _: CurrentUser,
    last_event_id: Annotated[str | None, Header()] = None,
) -> AsyncIterator[ServerSentEvent]:
    """The browser sends Last-Event-ID when it reconnects, so short gaps are filled in."""
    hub: EventHub = request.app.state.hub
    deadline = time.monotonic() + _STREAM_SECONDS
    with hub.subscribe() as queue:
        yield ServerSentEvent(event="hello", data={}, retry=2000)
        sent = 0
        if last_event_id and last_event_id.isdigit():
            for event in await hub.since(int(last_event_id)):
                sent = event.id
                yield _message(event)
        while (left := deadline - time.monotonic()) > 0:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=left)
            except TimeoutError:
                return
            if event is None or event.id > sent:
                yield _message(event)


@router.get("/api/evaluation", tags=["evaluation"])
def evaluation(_: CurrentUser, state: State) -> list[EvaluationReport]:
    """The reports that `invoice-audit eval` wrote, as they are in the repository."""
    reports = []
    for path in sorted(state.settings.results_dir.glob("*.json")):
        data: dict[str, Any] = json.loads(path.read_text("utf-8"))
        if "audit" in data and "reading" in data:
            reports.append(EvaluationReport(name=path.stem, **data))
    return reports


@router.get("/healthz", tags=["health"])
def alive() -> Health:
    return Health(status="ok")


@router.get("/readyz", tags=["health"])
def ready(state: State, response: Response) -> Health:
    try:
        with state.sessions() as db:
            db.execute(text("select 1"))
    except Exception:
        response.status_code = 503
        return Health(status="unavailable")
    return Health(status="ok")


@router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


class QueueCollector(Collector):
    """Queue length, read from the database when Prometheus asks."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    def collect(self) -> Iterator[GaugeMetricFamily]:
        gauge = GaugeMetricFamily("invoice_audit_open_jobs", "Jobs by status", labels=["status"])
        with self._sessions() as db:
            depths = queue_depths(db)
        for status in ("queued", "running", "dead"):
            gauge.add_metric([status], depths.get(status, 0))
        yield gauge
