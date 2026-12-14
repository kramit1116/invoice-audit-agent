import random
import uuid

import pytest
from sqlalchemy import func, select

from invoice_audit.db.models import (
    AuditEntry,
    AuditRun,
    Decision,
    ExtractionRow,
    Job,
    Payable,
    RegisterEntry,
)
from invoice_audit.domain.findings import Code
from invoice_audit.extraction.corrections import BadCorrection, Corrections
from invoice_audit.services.review import (
    AlreadyPaid,
    Conflict,
    MissingForPayment,
    ReasonNeeded,
    Request,
    decide,
    requeue,
)
from invoice_audit.synth.errors import inject
from invoice_audit.synth.world import CaseFactory
from invoice_audit.workflow.steps import load_results

from .conftest import World


def codes(world: World, invoice_id: uuid.UUID, revision: int = 1) -> set[str]:
    with world.sessions() as db:
        run = db.get_one(AuditRun, (invoice_id, revision))
        return {finding.code for group in load_results(run).values() for finding in group}


def send(world: World, invoice_id: uuid.UUID, request: Request) -> int:
    with world.sessions.begin() as db:
        return decide(db, invoice_id, request, world.reviewer)


def test_a_clean_invoice_waits_for_a_person_and_is_then_paid_once(
    world: World, factory: CaseFactory
) -> None:
    case = factory.make()
    invoice_id = world.upload(case)
    worker = world.worker()
    assert worker.run_once()
    invoice = world.invoice(invoice_id)
    assert (invoice.status, invoice.finding_count, invoice.at_risk) == ("needs_review", 0, 0)
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Payable)) == 0

    send(world, invoice_id, Request("approve", invoice.version))
    assert world.invoice(invoice_id).status == "finalising"
    assert worker.run_once()
    assert not worker.run_once()
    assert world.invoice(invoice_id).status == "approved"
    with world.sessions() as db:
        payable = db.scalars(select(Payable)).one()
        assert payable.amount == case.bill.total
        actions = list(db.scalars(select(AuditEntry.action).order_by(AuditEntry.id)))
    assert actions == ["uploaded", "audited", "approved", "payable_created"]


def test_findings_reach_the_reviewer_with_the_money_at_risk(
    world: World, factory: CaseFactory, rng: random.Random
) -> None:
    case = inject(factory.make(), (Code.PRICE_ABOVE_ORDER,), rng, factory)
    invoice_id = world.upload(case)
    world.worker().run_once()
    invoice = world.invoice(invoice_id)
    assert codes(world, invoice_id) == {Code.PRICE_ABOVE_ORDER}
    assert invoice.at_risk == case.at_risk
    assert invoice.top_severity == "high"
    with pytest.raises(ReasonNeeded):
        send(world, invoice_id, Request("approve", invoice.version))
    with pytest.raises(ReasonNeeded):
        send(world, invoice_id, Request("reject", invoice.version))
    send(world, invoice_id, Request("reject", invoice.version, reason="Price was not agreed"))
    world.worker().run_once()
    assert world.invoice(invoice_id).status == "rejected"
    with world.sessions() as db:
        assert db.scalars(select(Payable)).all() == []
        assert (
            not db.scalars(select(RegisterEntry).where(RegisterEntry.invoice_id == invoice_id))
            .one()
            .active
        )


def test_a_correction_makes_a_new_revision_and_runs_only_affected_rules(
    world: World, factory: CaseFactory, rng: random.Random
) -> None:
    case = inject(factory.make(), (Code.ORDER_NOT_FOUND,), rng, factory)
    invoice_id = world.upload(case)
    world.worker().run_once()
    version = world.invoice(invoice_id).version
    order = case.records.order
    assert order is not None
    fix = Corrections(fields={"po_number": order.number})
    send(world, invoice_id, Request("correct", version, corrections=fix))
    world.worker().run_once()

    invoice = world.invoice(invoice_id)
    assert (invoice.status, invoice.revision, invoice.finding_count) == ("needs_review", 2, 0)
    with world.sessions() as db:
        first = db.get_one(ExtractionRow, (invoice_id, 1))
        second = db.get_one(ExtractionRow, (invoice_id, 2))
        rerun = db.get_one(AuditRun, (invoice_id, 2)).rules_run
    assert first.data["invoice"]["po_number"] == case.bill.po_number
    assert second.data["invoice"]["po_number"] == order.number
    assert second.data["fields"]["po_number"]["status"] == "corrected"
    assert "order_exists" in rerun
    assert "supplier_gstin_is_valid" not in rerun


def test_a_typing_mistake_in_a_correction_is_refused(world: World, factory: CaseFactory) -> None:
    invoice_id = world.upload(factory.make())
    world.worker().run_once()
    version = world.invoice(invoice_id).version
    for path, text in (("invoice_date", "soon"), ("lines.0.quantity", "many"), ("nope", "1")):
        request = Request("correct", version, corrections=Corrections(fields={path: text}))
        with pytest.raises(BadCorrection):
            send(world, invoice_id, request)
    assert world.invoice(invoice_id).version == version


def test_two_reviewers_cannot_both_decide(world: World, factory: CaseFactory) -> None:
    invoice_id = world.upload(factory.make())
    world.worker().run_once()
    version = world.invoice(invoice_id).version
    send(world, invoice_id, Request("approve", version))
    with pytest.raises(Conflict):
        send(world, invoice_id, Request("reject", version, reason="late"))
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Decision)) == 1


def test_the_same_file_twice_is_one_invoice(world: World, factory: CaseFactory) -> None:
    case = factory.make()
    assert world.upload(case) == world.upload(case)
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1


def test_a_duplicate_in_a_new_file_is_flagged_and_can_never_be_paid_twice(
    world: World, factory: CaseFactory
) -> None:
    case = factory.make()
    first, second = world.upload(case), world.upload(case, layout="ledger")
    assert first != second
    worker = world.worker()
    while worker.run_once():
        pass
    assert codes(world, first) == set()
    assert codes(world, second) == {Code.DUPLICATE_EXACT}

    # Both decisions are accepted before either payment exists.
    send(world, first, Request("approve", world.invoice(first).version))
    send(world, second, Request("approve", world.invoice(second).version, reason="looks fine"))
    while worker.run_once():
        pass
    assert world.invoice(first).status == "approved"
    blocked = world.invoice(second)
    assert blocked.status == "needs_review"
    assert "already been sent for payment" in (blocked.problem or "")
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Payable)) == 1
    with pytest.raises(AlreadyPaid):
        send(world, second, Request("approve", blocked.version, reason="again"))


def test_a_damaged_file_goes_to_the_dead_letter_state_at_once(world: World) -> None:
    from invoice_audit.documents.limits import Limits
    from invoice_audit.services.intake import receive

    with world.sessions.begin() as db:
        got = receive(db, world.files, Limits(), b"%PDF-1.7\nrubbish", "bad.pdf", world.reviewer)
    world.worker().run_once()
    invoice = world.invoice(got.invoice_id)
    assert invoice.status == "failed"
    assert "damaged" in (invoice.problem or "")
    with world.sessions() as db:
        assert db.scalars(select(Job.status)).one() == "dead"


class BrokenReader:
    """Fails a given number of times, then reads normally."""

    name = "broken"

    def __init__(self, failures: int) -> None:
        self.failures = failures

    def read(self, lines: object) -> object:
        from invoice_audit.extraction.readers import RulesReader

        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("secret document text")
        return RulesReader().read(lines)  # type: ignore[arg-type]


def test_a_failing_job_is_retried_then_buried_then_can_be_queued_again(
    world: World, factory: CaseFactory
) -> None:
    invoice_id = world.upload(factory.make())
    reader = BrokenReader(failures=3)
    worker = world.worker(reader=reader)
    for _ in range(3):
        assert worker.run_once()
    assert world.invoice(invoice_id).status == "failed"
    assert not worker.run_once()
    with world.sessions() as db:
        job = db.scalars(select(Job)).one()
        assert (job.status, job.attempts, job.last_error) == ("dead", 3, "RuntimeError")

    with world.sessions.begin() as db:
        requeue(db, invoice_id, world.reviewer)
    assert worker.run_once()
    assert world.invoice(invoice_id).status == "needs_review"


def test_a_worker_that_lost_its_lease_writes_nothing(world: World, factory: CaseFactory) -> None:
    from invoice_audit.workflow import jobs
    from invoice_audit.workflow.steps import LostLease, Steps

    invoice_id = world.upload(factory.make())
    slow = jobs.claim(world.sessions, "slow", lease_seconds=-1)  # expired at once
    assert slow is not None
    fast = jobs.claim(world.sessions, "fast", lease_seconds=60)
    assert fast is not None
    assert fast.id == slow.id
    assert not jobs.renew(world.sessions, slow.id, "slow", 60)
    from invoice_audit.documents.limits import Limits

    steps = Steps(world.sessions, world.files, world.reader, Limits(), slow.id, "slow")
    with pytest.raises(LostLease):
        steps.extract(invoice_id, 1)
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(ExtractionRow)) == 0


def test_clearing_the_date_does_not_open_a_way_to_pay_twice(
    world: World, factory: CaseFactory
) -> None:
    case = factory.make()
    first, second = world.upload(case), world.upload(case, layout="ledger")
    worker = world.worker()
    while worker.run_once():
        pass
    send(world, first, Request("approve", world.invoice(first).version))
    while worker.run_once():
        pass
    assert world.invoice(first).status == "approved"

    send(
        world,
        second,
        Request(
            "correct",
            world.invoice(second).version,
            corrections=Corrections(fields={"invoice_date": None}),
        ),
    )
    while worker.run_once():
        pass
    assert Code.DUPLICATE_LIKELY in codes(world, second, revision=2)
    assert Code.FIELD_UNCERTAIN in codes(world, second, revision=2)
    # Without a date there is no financial year, so the approval is refused, reason or not.
    with pytest.raises(MissingForPayment):
        send(world, second, Request("approve", world.invoice(second).version, reason="trust me"))
    with world.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Payable)) == 1


def test_an_invoice_nobody_has_read_yet_cannot_be_decided(
    world: World, factory: CaseFactory
) -> None:
    invoice_id = world.upload(factory.make())  # no worker has run, so nothing is extracted
    version = world.invoice(invoice_id).version
    fix = Corrections(fields={"supplier_name": "Someone"})
    for request in (Request("approve", version), Request("correct", version, corrections=fix)):
        with pytest.raises(Conflict):
            send(world, invoice_id, request)
    assert world.invoice(invoice_id).version == version
