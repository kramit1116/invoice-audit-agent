"""Kill the worker process with SIGKILL at every step, then let another worker continue.

"after" is the hard case: the step has committed its writes, but LangGraph has not saved the
checkpoint, so the next worker runs the same step again.
"""

import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from invoice_audit.db.models import (
    AuditEntry,
    AuditRun,
    Decision,
    DocumentRow,
    ExtractionRow,
    Job,
    MatchRow,
    Payable,
    RegisterEntry,
)
from invoice_audit.extraction.corrections import Corrections
from invoice_audit.services.review import Request, decide
from invoice_audit.synth.world import CaseFactory
from invoice_audit.workflow.worker import Worker

from .conftest import World

BACKEND = Path(__file__).parents[2]
MOMENTS = ("before", "after")
STEPS = ("extract", "validate", "match", "audit", "explain", "open_review")


def kill_worker_at(world: World, step: str, when: str) -> None:
    command = [
        sys.executable, "-m", "tests.integration.crash_worker",
        world.urls.app, str(world.files._root), step, when,
    ]  # fmt: skip
    with subprocess.Popen(command, cwd=BACKEND, stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout is not None
        assert process.stdout.readline() == "frozen\n", "the worker never reached the step"
        process.send_signal(signal.SIGKILL)
        assert process.wait(timeout=10) == -signal.SIGKILL


def continue_with(worker: Worker) -> None:
    """The dead worker's lease lasts one second; nothing can be claimed before that."""
    deadline = time.monotonic() + 10
    while not worker.run_once():
        assert time.monotonic() < deadline, "the job was never picked up again"
        time.sleep(0.05)


def count(world: World, table: type[object]) -> int:
    with world.sessions() as db:
        return db.scalar(select(func.count()).select_from(table)) or 0


def history(world: World) -> list[str]:
    with world.sessions() as db:
        return list(db.scalars(select(AuditEntry.action).order_by(AuditEntry.id)))


def send(world: World, invoice_id: uuid.UUID, request: Request) -> None:
    with world.sessions.begin() as db:
        decide(db, invoice_id, request, world.reviewer)


@pytest.mark.parametrize("when", MOMENTS)
@pytest.mark.parametrize("step", STEPS)
def test_killed_while_processing(world: World, factory: CaseFactory, step: str, when: str) -> None:
    invoice_id = world.upload(factory.make())
    kill_worker_at(world, step, when)
    worker = world.worker()
    continue_with(worker)

    invoice = world.invoice(invoice_id)
    assert invoice.status == "needs_review"
    assert invoice.version == 3  # queued -> processing -> needs_review, each exactly once
    for table in (DocumentRow, ExtractionRow, MatchRow, AuditRun):
        assert count(world, table) == 1, table
    assert history(world) == ["uploaded", "audited"]
    with world.sessions() as db:
        job = db.scalars(select(Job)).one()
        assert (job.status, job.attempts) == ("done", 2)
        own = select(RegisterEntry).where(RegisterEntry.invoice_id == invoice_id)
        assert len(db.scalars(own).all()) == 1


@pytest.mark.parametrize("when", MOMENTS)
def test_killed_while_paying(world: World, factory: CaseFactory, when: str) -> None:
    invoice_id = world.upload(factory.make())
    worker = world.worker()
    worker.run_once()
    send(world, invoice_id, Request("approve", world.invoice(invoice_id).version))
    kill_worker_at(world, "finalise", when)
    continue_with(worker)

    assert world.invoice(invoice_id).status == "approved"
    assert count(world, Payable) == 1
    assert history(world) == ["uploaded", "audited", "approved", "payable_created"]


@pytest.mark.parametrize("when", MOMENTS)
def test_killed_while_correcting(world: World, factory: CaseFactory, when: str) -> None:
    invoice_id = world.upload(factory.make())
    worker = world.worker()
    worker.run_once()
    fix = Corrections(fields={"supplier_name": "Corrected Name"})
    send(
        world,
        invoice_id,
        Request("correct", world.invoice(invoice_id).version, corrections=fix),
    )
    kill_worker_at(world, "correct", when)
    continue_with(worker)

    invoice = world.invoice(invoice_id)
    assert (invoice.status, invoice.revision) == ("needs_review", 2)
    with world.sessions() as db:
        corrected = db.get_one(ExtractionRow, (invoice_id, 2))
    assert corrected.data["invoice"]["supplier_name"] == "Corrected Name"
    assert count(world, ExtractionRow) == 2
    assert count(world, Decision) == 1


def test_a_document_that_keeps_killing_workers_is_given_up(
    world: World, factory: CaseFactory
) -> None:
    invoice_id = world.upload(factory.make())
    for _ in range(3):
        kill_worker_at(world, "extract", "before")
        time.sleep(1.1)
    continue_with(world.worker())
    assert world.invoice(invoice_id).status == "failed"
    with world.sessions() as db:
        assert db.scalars(select(Job.status)).one() == "dead"
