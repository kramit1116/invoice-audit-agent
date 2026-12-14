"""Record what a reviewer decided. The worker carries it out."""

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from invoice_audit.db.models import (
    AuditEntry,
    Decision,
    ExtractionRow,
    InvoiceRow,
    Job,
    MatchRow,
    Payable,
)
from invoice_audit.domain.invoice import Extraction
from invoice_audit.domain.records import Records
from invoice_audit.extraction.corrections import Corrections, apply_corrections
from invoice_audit.services.intake import Actor
from invoice_audit.telemetry import DECISIONS
from invoice_audit.workflow.jobs import enqueue
from invoice_audit.workflow.steps import NotPayable, add_event, payment_key

Action = Literal["approve", "reject", "correct"]


class ReviewError(Exception):
    """Base for refusals that the API turns into a 4xx answer."""


class NotFound(ReviewError):
    pass


class Conflict(ReviewError):
    """The invoice changed since the reviewer loaded it, or it is not waiting for a decision."""


class ReasonNeeded(ReviewError):
    pass


class AlreadyPaid(ReviewError):
    pass


class MissingForPayment(ReviewError):
    """The number or the date is not known, so the invoice cannot be approved yet."""


@dataclass(frozen=True, slots=True)
class Request:
    action: Action
    expected_version: int
    reason: str | None = None
    corrections: Corrections | None = None


CHANGED = "Someone else has changed this invoice. Reload it and decide again."


def decide(db: Session, invoice_id: uuid.UUID, request: Request, actor: Actor) -> int:
    """Returns the new version. Raises before anything is written if the decision cannot stand."""
    invoice = db.get(InvoiceRow, invoice_id)
    if invoice is None:
        raise NotFound("There is no such invoice.")
    if invoice.status != "needs_review":
        # An invoice that was never read has nothing to check a payment or correction against.
        raise Conflict(CHANGED)
    reason = (request.reason or "").strip() or None
    if request.action == "reject" and reason is None:
        raise ReasonNeeded("Say why the invoice is rejected.")
    if request.action == "approve":
        if invoice.top_severity == "high" and reason is None:
            raise ReasonNeeded("This invoice has a high-severity finding. Say why it can be paid.")
        _refuse_second_payment(db, invoice)
    changed: set[str] = set()
    corrections = request.corrections or Corrections()
    if request.action == "correct":
        stored = db.get_one(ExtractionRow, (invoice_id, invoice.revision))
        # Raises BadCorrection now, while the reviewer can still fix the typing mistake.
        _, changed = apply_corrections(Extraction.model_validate(stored.data), corrections)
        if not changed:
            raise ReasonNeeded("Nothing was changed.")

    # The version check and the status change are one statement, so of two reviewers one wins.
    status = "processing" if request.action == "correct" else "finalising"
    version: int | None = db.scalar(
        update(InvoiceRow)
        .where(
            InvoiceRow.id == invoice_id,
            InvoiceRow.version == request.expected_version,
            InvoiceRow.status == "needs_review",
        )
        .values(status=status, version=InvoiceRow.version + 1, problem=None)
        .returning(InvoiceRow.version)
    )
    if version is None:
        raise Conflict(CHANGED)
    db.add(
        Decision(
            invoice_id=invoice_id,
            revision=invoice.revision,
            action=request.action,
            reason=reason,
            corrections=corrections.model_dump(),
            user_id=actor.id,
        )
    )
    db.add(
        AuditEntry(
            actor_id=actor.id,
            actor=actor.email,
            action={"approve": "approved", "reject": "rejected", "correct": "corrected"}[
                request.action
            ],
            invoice_id=invoice_id,
            details={
                "revision": invoice.revision,
                "reason": reason,
                **({"corrections": corrections.model_dump()} if changed else {}),
            },
        )
    )
    add_event(db, invoice_id, "status", status=status)
    enqueue(db, invoice_id)
    DECISIONS.labels(request.action).inc()
    return version


def _refuse_second_payment(db: Session, invoice: InvoiceRow) -> None:
    """A friendly early answer. The unique key on payables is what guarantees it."""
    stored = db.get_one(ExtractionRow, (invoice.id, invoice.revision))
    extraction = Extraction.model_validate(stored.data)
    records = Records.model_validate(db.get_one(MatchRow, (invoice.id, invoice.revision)).records)
    try:
        supplier, number_key, year = payment_key(extraction.invoice, records, extraction)
    except NotPayable as error:
        raise MissingForPayment(str(error)) from error
    paid = db.scalar(
        select(Payable.invoice_id).where(
            Payable.supplier_gstin == supplier,
            Payable.number_key == number_key,
            Payable.financial_year == year,
        )
    )
    if paid is not None:
        raise AlreadyPaid("This invoice number from this supplier was already sent for payment.")


def requeue(db: Session, invoice_id: uuid.UUID, actor: Actor) -> None:
    """Give a dead job another chance."""
    dead = db.scalar(
        select(Job)
        .where(Job.invoice_id == invoice_id, Job.status == "dead")
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    changed = db.scalar(
        update(InvoiceRow)
        .where(InvoiceRow.id == invoice_id, InvoiceRow.status == "failed")
        .values(status="queued", version=InvoiceRow.version + 1, problem=None)
        .returning(InvoiceRow.id)
    )
    if dead is None or changed is None:
        raise Conflict("This invoice is not in the failed state.")
    enqueue(db, invoice_id)
    db.add(
        AuditEntry(
            actor_id=actor.id,
            actor=actor.email,
            action="requeued",
            invoice_id=invoice_id,
            details={},
        )
    )
    add_event(db, invoice_id, "status", status="queued")
