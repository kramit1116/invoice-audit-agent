"""Tables. Anything a retry could write twice has a natural key with a unique constraint."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Json = dict[str, Any]


class Base(DeclarativeBase):
    type_annotation_map = {  # noqa: RUF012 - read by SQLAlchemy
        str: Text,
        datetime: DateTime(timezone=True),
        Json: JSONB,
        list[Json]: JSONB,
        uuid.UUID: UUID(as_uuid=True),
        Decimal: Numeric,
    }


def _now() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


# --- people ---------------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]  # reviewer or admin
    password_hash: Mapped[str]
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = _now()


class Session(Base):
    """Only a hash of the token is stored, so a copy of this table cannot be used to sign in."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = _now()
    expires_at: Mapped[datetime]


# --- company records ------------------------------------------------------------------------


class CompanyRegistration(Base):
    __tablename__ = "company_registrations"

    gstin: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]


class SupplierRow(Base):
    __tablename__ = "suppliers"

    gstin: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"

    number: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(index=True)
    supplier_gstin: Mapped[str] = mapped_column(index=True)
    buyer_gstin: Mapped[str]
    order_date: Mapped[date]
    lines: Mapped[list[Json]]


class GoodsReceiptRow(Base):
    __tablename__ = "goods_receipts"

    number: Mapped[str] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(
        ForeignKey("purchase_orders.number", ondelete="CASCADE"), index=True
    )
    receipt_date: Mapped[date]
    lines: Mapped[list[Json]]


class RegisterEntry(Base):
    """Every invoice the company knows about: imported history and invoices audited here."""

    __tablename__ = "invoice_register"

    id: Mapped[str] = mapped_column(primary_key=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), unique=True
    )
    supplier_gstin: Mapped[str] = mapped_column(index=True)
    invoice_number: Mapped[str | None]
    invoice_date: Mapped[date | None]
    grand_total: Mapped[int | None] = mapped_column(BigInteger)
    order_number: Mapped[str | None]
    billed: Mapped[Json]
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    registered_at: Mapped[datetime] = _now()


# --- invoices -------------------------------------------------------------------------------


class InvoiceRow(Base):
    __tablename__ = "invoices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    sha256: Mapped[str] = mapped_column(unique=True)  # the same file twice is the same invoice
    file_name: Mapped[str]
    kind: Mapped[str]
    size_bytes: Mapped[int]
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = _now()
    status: Mapped[str] = mapped_column(server_default="queued", index=True)
    version: Mapped[int] = mapped_column(Integer, server_default="1")  # for optimistic locking
    revision: Mapped[int] = mapped_column(Integer, server_default="1")  # grows with corrections
    problem: Mapped[str | None]

    # Copied from the current extraction and audit so that the queue is one simple query.
    supplier_name: Mapped[str | None]
    invoice_number: Mapped[str | None]
    invoice_date: Mapped[date | None]
    grand_total: Mapped[int | None] = mapped_column(BigInteger)
    at_risk: Mapped[int] = mapped_column(BigInteger, server_default="0")
    finding_count: Mapped[int] = mapped_column(Integer, server_default="0")
    top_severity: Mapped[str | None]
    headline: Mapped[str | None]  # title of the first finding


class DocumentRow(Base):
    """Words and their positions. The page images are in the file store."""

    __tablename__ = "documents"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[Json]


class ExtractionRow(Base):
    __tablename__ = "extractions"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    reader: Mapped[str]
    data: Mapped[Json]
    changed: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))
    created_at: Mapped[datetime] = _now()


class ModelAnswer(Base):
    """Answers by request key, so that a restarted worker does not ask the model again."""

    __tablename__ = "model_answers"

    key: Mapped[str] = mapped_column(primary_key=True)
    provider: Mapped[str]
    answer: Mapped[str]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    seconds: Mapped[Decimal]
    created_at: Mapped[datetime] = _now()


class MatchRow(Base):
    """The records the audit used, kept as they were at that moment."""

    __tablename__ = "matches"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    records: Mapped[Json]
    created_at: Mapped[datetime] = _now()


class AuditRun(Base):
    __tablename__ = "audit_runs"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    results: Mapped[Json]  # findings per rule
    rules_run: Mapped[list[str]] = mapped_column(JSONB)
    at_risk: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[str | None]  # draft message to the supplier
    note_author: Mapped[str | None]
    created_at: Mapped[datetime] = _now()


class Decision(Base):
    __tablename__ = "decisions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int]
    action: Mapped[str]  # approve, reject, correct
    reason: Mapped[str | None]
    corrections: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _now()
    applied_at: Mapped[datetime | None]


class Payable(Base):
    """Hand-over to the payment system. This is the side effect that must happen once."""

    __tablename__ = "payables"
    __table_args__ = (
        UniqueConstraint("supplier_gstin", "number_key", "financial_year", name="one_payment"),
    )

    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), primary_key=True)
    supplier_gstin: Mapped[str]
    number_key: Mapped[str]
    financial_year: Mapped[str]
    amount: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _now()


# --- work and history -----------------------------------------------------------------------


class Job(Base):
    """One job means: take this invoice as far as it can go."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "one_open_job_per_invoice",
            "invoice_id",
            unique=True,
            postgresql_where=text("status in ('queued', 'running')"),
        ),
        Index("jobs_to_do", "status", "run_after"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(server_default="queued")  # queued, running, done, dead
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    run_after: Mapped[datetime] = _now()
    worker: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    last_error: Mapped[str | None]
    trace_parent: Mapped[str | None]
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None]


class Event(Base):
    """What the live screen needs to know. Safe to delete after a few days."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID]
    kind: Mapped[str]
    data: Mapped[Json]
    created_at: Mapped[datetime] = _now()


class AuditEntry(Base):
    """Who did what. The database refuses to change or delete rows here."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = _now()
    actor_id: Mapped[uuid.UUID | None]  # no foreign key: history outlives accounts
    actor: Mapped[str]
    action: Mapped[str]
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    details: Mapped[Json] = mapped_column(server_default=text("'{}'"))
