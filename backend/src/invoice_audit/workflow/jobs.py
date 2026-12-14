"""The job queue: a Postgres table with leases."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from invoice_audit.db.models import Decision, InvoiceRow, Job
from invoice_audit.db.session import Sessions
from invoice_audit.telemetry import current_trace_parent
from invoice_audit.workflow.steps import add_event, add_system_entry

_OPEN = ("queued", "running")


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: uuid.UUID
    invoice_id: uuid.UUID
    attempts: int
    trace_parent: str | None


def enqueue(db: Session, invoice_id: uuid.UUID) -> None:
    """Add a job in the caller's transaction.

    If one is still open, its row is locked first. The worker locks the same row when it finishes
    and then looks for new decisions, so a decision made in that moment cannot be missed.
    """
    still_open = db.scalar(
        select(Job.id).where(Job.invoice_id == invoice_id, Job.status.in_(_OPEN)).with_for_update()
    )
    if still_open is None:
        db.add(Job(invoice_id=invoice_id, trace_parent=current_trace_parent()))


_CLAIM = text("""
    update jobs set status = 'running', worker = :worker, attempts = attempts + 1,
           lease_until = clock_timestamp() + make_interval(secs => :lease)
    where id = (
        select id from jobs
        where (status = 'queued' and run_after <= clock_timestamp())
           or (status = 'running' and lease_until < clock_timestamp())
        order by run_after
        for update skip locked
        limit 1
    )
    returning id, invoice_id, attempts, trace_parent
""")


def claim(sessions: Sessions, worker: str, lease_seconds: float) -> ClaimedJob | None:
    """Take the oldest job that is waiting, or one whose worker stopped renewing its lease."""
    with sessions.begin() as db:
        row = db.execute(_CLAIM, {"worker": worker, "lease": lease_seconds}).first()
    return ClaimedJob(row.id, row.invoice_id, row.attempts, row.trace_parent) if row else None


def renew(sessions: Sessions, job_id: uuid.UUID, worker: str, lease_seconds: float) -> bool:
    with sessions.begin() as db:
        renewed = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.worker == worker, Job.status == "running")
            .values(lease_until=func.clock_timestamp() + timedelta(seconds=lease_seconds))
            .returning(Job.id)
        ).first()
    return renewed is not None


def _lock_own(db: Session, job: ClaimedJob, worker: str) -> Job | None:
    return db.scalar(
        select(Job)
        .where(Job.id == job.id, Job.worker == worker, Job.status == "running")
        .with_for_update()
    )


def next_decision(db: Session, invoice_id: uuid.UUID) -> Decision | None:
    return db.scalar(
        select(Decision)
        .where(Decision.invoice_id == invoice_id, Decision.applied_at.is_(None))
        .order_by(Decision.created_at)
        .limit(1)
    )


def finish(sessions: Sessions, job: ClaimedJob, worker: str) -> None:
    with sessions.begin() as db:
        row = _lock_own(db, job, worker)
        if row is None:
            return
        if next_decision(db, job.invoice_id) is not None:
            row.status, row.worker, row.attempts = "queued", None, 0
        else:
            row.status, row.finished_at = "done", func.now()


def retry_later(
    sessions: Sessions, job: ClaimedJob, worker: str, error: str, delay_seconds: float
) -> None:
    with sessions.begin() as db:
        row = _lock_own(db, job, worker)
        if row is not None:
            row.status, row.worker, row.last_error = "queued", None, error
            row.run_after = func.clock_timestamp() + timedelta(seconds=delay_seconds)


def bury(sessions: Sessions, job: ClaimedJob, worker: str, error: str, message: str) -> None:
    """Give up: the job is dead and the invoice says why. An admin can queue it again."""
    with sessions.begin() as db:
        row = _lock_own(db, job, worker)
        if row is None:
            return
        row.status, row.last_error, row.finished_at = "dead", error, func.now()
        db.execute(
            update(InvoiceRow)
            .where(InvoiceRow.id == job.invoice_id)
            .values(status="failed", problem=message, version=InvoiceRow.version + 1)
        )
        add_event(db, job.invoice_id, "status", status="failed")
        add_system_entry(db, job.invoice_id, "processing_failed", error=error)


def queue_depths(db: Session) -> dict[str, Any]:
    rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    return {status: count for status, count in rows if status != "done"}
