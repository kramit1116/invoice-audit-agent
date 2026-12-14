"""The worker process: claim a job, run the graph, keep the lease, handle failure."""

import os
import signal
import socket
import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg
import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from opentelemetry.trace import SpanKind

from invoice_audit.db.session import Sessions
from invoice_audit.documents.limits import DocumentRejected, Limits
from invoice_audit.extraction.provider import Provider, ProviderRefused
from invoice_audit.extraction.readers import Reader
from invoice_audit.storage import FileStore
from invoice_audit.telemetry import JOBS, context_from, tracer
from invoice_audit.workflow import jobs
from invoice_audit.workflow.graph import Graph, State, build_graph
from invoice_audit.workflow.steps import LostLease, Steps

log = structlog.get_logger()


@dataclass(slots=True)
class WorkerConfig:
    sessions: Sessions
    checkpointer: BaseCheckpointSaver[str]
    files: FileStore
    reader: Reader
    limits: Limits
    note_provider: Provider | None = None
    lease_seconds: float = 30.0
    poll_seconds: float = 2.0
    max_attempts: int = 3
    retry_seconds: float = 5.0
    listen_url: str | None = None


class Worker:
    def __init__(self, config: WorkerConfig) -> None:
        self._config = config
        self.name = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._stop = threading.Event()

    def stop(self, *_: object) -> None:
        """Finish the current job, then leave."""
        self._stop.set()

    def run_forever(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        log.info("worker started", worker=self.name, reader=self._config.reader.name)
        wait = self._listener()
        while not self._stop.is_set():
            try:
                if not self.run_once():
                    wait()
            except Exception:
                # Usually the database is restarting. The lease protects any job in progress.
                log.exception("worker loop failed, trying again")
                self._stop.wait(self._config.poll_seconds)
        log.info("worker stopped", worker=self.name)

    def _listener(self) -> Callable[[], None]:
        """Wake up as soon as a job is added; poll as well, for expired leases and retries."""
        config = self._config
        connection: psycopg.Connection[Any] | None = None

        def wait() -> None:
            nonlocal connection
            if config.listen_url is None:
                self._stop.wait(config.poll_seconds)
                return
            if connection is None or connection.closed:
                connection = psycopg.connect(config.listen_url, autocommit=True)
                connection.execute("listen jobs")
                return  # a job may have arrived before the listen
            for _ in connection.notifies(timeout=config.poll_seconds, stop_after=1):
                pass

        return wait

    def run_once(self) -> bool:
        """Returns False when there was nothing to do."""
        config = self._config
        job = jobs.claim(config.sessions, self.name, config.lease_seconds)
        if job is None:
            return False
        if job.attempts > config.max_attempts:
            # The earlier workers died without reporting anything, so stop feeding it new ones.
            self._give_up(job, "worker stopped unexpectedly", "Reading this document kept failing.")
            return True
        finished = threading.Event()
        heartbeat = threading.Thread(target=self._keep_lease, args=(job, finished), daemon=True)
        heartbeat.start()
        try:
            with (
                structlog.contextvars.bound_contextvars(
                    job_id=str(job.id), invoice_id=str(job.invoice_id)
                ),
                tracer.start_as_current_span(
                    "workflow.job", context=context_from(job.trace_parent), kind=SpanKind.CONSUMER
                ),
            ):
                self._process(job)
        finally:
            finished.set()
            heartbeat.join()
        return True

    def _process(self, job: jobs.ClaimedJob) -> None:
        config = self._config
        try:
            self._advance(job)
        except LostLease:
            log.warning("lease lost, leaving the job to its new owner")
            JOBS.labels("lost_lease").inc()
        except DocumentRejected as error:
            self._give_up(job, "document rejected", str(error))
        except ProviderRefused as error:
            self._give_up(job, str(error), "The model could not read this document.")
        except Exception as error:
            # The type only: a message from a library could quote the document.
            kind = type(error).__name__
            if job.attempts >= config.max_attempts:
                log.error(
                    "job failed for the last time", where=traceback.format_tb(error.__traceback__)
                )
                self._give_up(job, kind, f"Processing failed {job.attempts} times ({kind}).")
            else:
                log.warning("job failed, will retry", error=kind, attempt=job.attempts)
                delay = config.retry_seconds * 2 ** (job.attempts - 1)
                jobs.retry_later(config.sessions, job, self.name, kind, delay)
                JOBS.labels("retried").inc()
        else:
            jobs.finish(config.sessions, job, self.name)
            JOBS.labels("done").inc()
            log.info("job finished", attempts=job.attempts)

    def _give_up(self, job: jobs.ClaimedJob, error: str, message: str) -> None:
        jobs.bury(self._config.sessions, job, self.name, error, message)
        JOBS.labels("dead").inc()
        log.error("job moved to the dead letter state", error=error, invoice=str(job.invoice_id))

    def _advance(self, job: jobs.ClaimedJob) -> None:
        """Start the graph, continue it after a crash, or hand it a person's decision."""
        config = self._config
        graph = build_graph(
            Steps(
                sessions=config.sessions,
                files=config.files,
                reader=config.reader,
                limits=config.limits,
                job_id=job.id,
                worker=self.name,
                note_provider=config.note_provider,
            ),
            config.checkpointer,
        )
        thread: Any = {"configurable": {"thread_id": str(job.invoice_id)}}
        snapshot = graph.get_state(thread)
        if not snapshot.values:
            self._run(graph, {"invoice_id": str(job.invoice_id), "revision": 1}, thread)
        elif snapshot.next and not snapshot.interrupts:
            self._run(graph, None, thread)  # the last worker died half way

        # Now the graph waits for a person, or has ended. A decision may already be there.
        snapshot = graph.get_state(thread)
        if snapshot.interrupts:
            with config.sessions() as db:
                decision = jobs.next_decision(db, job.invoice_id)
            if decision is not None:
                answer = {"decision_id": str(decision.id), "action": decision.action}
                self._run(graph, Command(resume=answer), thread)

    @staticmethod
    def _run(graph: Graph, value: State | Command[Any] | None, thread: Any) -> None:
        # "sync" saves each checkpoint before the next step starts.
        graph.invoke(value, thread, durability="sync")

    def _keep_lease(self, job: jobs.ClaimedJob, finished: threading.Event) -> None:
        config = self._config
        while not finished.wait(config.lease_seconds / 3):
            try:
                if not jobs.renew(config.sessions, job.id, self.name, config.lease_seconds):
                    return
            except Exception:
                log.warning("could not renew the lease")
