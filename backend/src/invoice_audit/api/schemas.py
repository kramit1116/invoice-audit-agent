"""What the API sends and accepts. Amounts are integer paise."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from invoice_audit.domain.findings import Finding
from invoice_audit.domain.invoice import Extraction
from invoice_audit.domain.records import GoodsReceipt, PurchaseOrder
from invoice_audit.extraction.corrections import Corrections

Role = Literal["reviewer", "admin"]
Status = Literal[
    "queued", "processing", "needs_review", "finalising", "approved", "rejected", "failed"
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Problem(BaseModel):
    """Every error answer has this shape."""

    code: str
    message: str
    field: str | None = None


class Login(Strict):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class Me(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    role: Role


class InvoiceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_name: str
    status: Status
    version: int
    uploaded_at: datetime
    supplier_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    grand_total: int | None
    at_risk: int
    finding_count: int
    top_severity: Literal["high", "medium", "low"] | None
    headline: str | None
    problem: str | None


class InvoicePage(BaseModel):
    items: list[InvoiceSummary]
    total: int
    counts: dict[str, int]  # invoices in each status
    waiting_at_risk: int  # money at risk in invoices that wait for a decision


class UploadAnswer(BaseModel):
    id: uuid.UUID
    is_new: bool


class PageInfo(BaseModel):
    number: int
    width: float
    height: float
    source: Literal["text", "ocr"]


class HistoryEntry(BaseModel):
    at: datetime
    actor: str
    action: str
    details: dict[str, Any]


class InvoiceDetail(InvoiceSummary):
    revision: int
    pages: list[PageInfo]
    extraction: Extraction | None
    findings: list[Finding]
    note: str | None
    note_author: str | None
    order: PurchaseOrder | None
    receipts: list[GoodsReceipt]
    line_matches: list[int | None]  # order line number for each invoice line
    history: list[HistoryEntry]
    next_waiting: uuid.UUID | None


class DecisionRequest(Strict):
    action: Literal["approve", "reject", "correct"]
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=2000)
    corrections: Corrections | None = None


class DecisionAnswer(BaseModel):
    version: int


class UserRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    role: Role
    active: bool
    created_at: datetime


class NewUser(Strict):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=200)
    name: str = Field(min_length=1, max_length=100)
    role: Role
    password: str = Field(min_length=12, max_length=200)


class UserChange(Strict):
    active: bool


class FailedJob(BaseModel):
    invoice_id: uuid.UUID
    file_name: str
    attempts: int
    error: str | None
    problem: str | None
    failed_at: datetime | None


class AuditLogRow(HistoryEntry):
    id: int
    invoice_id: uuid.UUID | None


class AuditLogPage(BaseModel):
    items: list[AuditLogRow]
    next_before: int | None


class EvaluationReport(BaseModel):
    """One file from results/, without the per-invoice rows."""

    name: str
    split: str
    reader: str
    run: dict[str, Any]
    audit: dict[str, Any]
    reading: dict[str, Any]
    speed: dict[str, Any]


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
