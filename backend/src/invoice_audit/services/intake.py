"""Accept an uploaded file."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from invoice_audit.db.models import AuditEntry, InvoiceRow
from invoice_audit.documents.limits import Limits, check_size, sniff
from invoice_audit.storage import FileStore
from invoice_audit.workflow.jobs import enqueue
from invoice_audit.workflow.steps import add_event


@dataclass(frozen=True, slots=True)
class Actor:
    """The signed-in person, as written to the audit log."""

    id: uuid.UUID
    email: str


@dataclass(frozen=True, slots=True)
class Received:
    invoice_id: uuid.UUID
    is_new: bool


def receive(
    db: Session, files: FileStore, limits: Limits, data: bytes, file_name: str, actor: Actor
) -> Received:
    """Store the file, add the invoice and queue it. The same bytes always give the same invoice."""
    check_size(len(data), limits)
    kind = sniff(data)
    digest = files.save(data)  # before the row, so that a row always has its file
    invoice_id = db.scalar(
        insert(InvoiceRow)
        .values(
            id=uuid.uuid4(),
            sha256=digest,
            file_name=clean_file_name(file_name),
            kind=kind,
            size_bytes=len(data),
            uploaded_by=actor.id,
        )
        .on_conflict_do_nothing(index_elements=[InvoiceRow.sha256])
        .returning(InvoiceRow.id)
    )
    if invoice_id is None:
        return Received(
            db.scalars(select(InvoiceRow.id).where(InvoiceRow.sha256 == digest)).one(), False
        )
    enqueue(db, invoice_id)
    db.add(
        AuditEntry(
            actor_id=actor.id,
            actor=actor.email,
            action="uploaded",
            invoice_id=invoice_id,
            details={"file_name": clean_file_name(file_name), "sha256": digest},
        )
    )
    add_event(db, invoice_id, "status", status="queued")
    return Received(invoice_id, True)


def clean_file_name(name: str) -> str:
    """Only for display; files are stored under their digest."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    printable = "".join(char for char in base if char.isprintable()).strip()
    return printable[:120] or "unnamed"
