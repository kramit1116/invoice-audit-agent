"""Queue, upload, one invoice, its pages, and decisions."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from invoice_audit.api.deps import CurrentUser, Db, State, actor
from invoice_audit.api.errors import ApiError
from invoice_audit.api.schemas import (
    DecisionAnswer,
    DecisionRequest,
    HistoryEntry,
    InvoiceDetail,
    InvoicePage,
    InvoiceSummary,
    PageInfo,
    Status,
    UploadAnswer,
)
from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.engine import ordered
from invoice_audit.db.models import (
    AuditEntry,
    AuditRun,
    DocumentRow,
    ExtractionRow,
    InvoiceRow,
    MatchRow,
)
from invoice_audit.domain.invoice import Extraction
from invoice_audit.domain.records import Records
from invoice_audit.services.intake import receive
from invoice_audit.services.review import Request as ReviewRequest
from invoice_audit.services.review import decide
from invoice_audit.workflow.steps import load_results

router = APIRouter(prefix="/api/invoices", tags=["invoices"])


@router.get("")
def list_invoices(
    db: Db,
    _: CurrentUser,
    status: Annotated[list[Status] | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    sort: Literal["risk", "newest"] = "risk",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InvoicePage:
    query = select(InvoiceRow)
    if status:
        query = query.where(InvoiceRow.status.in_(status))
    if search and (words := search.strip()):
        query = query.where(
            or_(
                InvoiceRow.supplier_name.icontains(words, autoescape=True),
                InvoiceRow.invoice_number.icontains(words, autoescape=True),
                InvoiceRow.file_name.icontains(words, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    newest = (InvoiceRow.uploaded_at.desc(), InvoiceRow.id)
    order = newest if sort == "newest" else (InvoiceRow.at_risk.desc(), *newest)
    rows = db.scalars(query.order_by(*order).limit(limit).offset(offset))
    counted = db.execute(select(InvoiceRow.status, func.count()).group_by(InvoiceRow.status))
    waiting = db.scalar(
        select(func.coalesce(func.sum(InvoiceRow.at_risk), 0)).where(
            InvoiceRow.status == "needs_review"
        )
    )
    return InvoicePage(
        items=[InvoiceSummary.model_validate(row) for row in rows],
        total=total,
        counts=dict(counted.all()),
        waiting_at_risk=int(waiting or 0),
    )


@router.post("", status_code=202)
def upload(
    file: Annotated[UploadFile, File()], db: Db, user: CurrentUser, state: State
) -> UploadAnswer:
    """Answers 202 for new files and for files that are already here; `is_new` tells them apart."""
    data = file.file.read(state.limits.max_bytes + 1)
    received = receive(db, state.files, state.limits, data, file.filename or "", actor(user))
    return UploadAnswer(id=received.invoice_id, is_new=received.is_new)


def _find(db: Session, invoice_id: uuid.UUID) -> InvoiceRow:
    row = db.get(InvoiceRow, invoice_id)
    if row is None:
        raise ApiError(404, "not_found", "There is no such invoice.")
    return row


@router.get("/{invoice_id}")
def show(invoice_id: uuid.UUID, db: Db, _: CurrentUser) -> InvoiceDetail:
    row = _find(db, invoice_id)
    key = (invoice_id, row.revision)
    document = db.get(DocumentRow, invoice_id)
    stored = db.get(ExtractionRow, key)
    match = db.get(MatchRow, key)
    run = db.get(AuditRun, key)
    extraction = Extraction.model_validate(stored.data) if stored else None
    records = Records.model_validate(match.records) if match else None
    history = db.scalars(
        select(AuditEntry).where(AuditEntry.invoice_id == invoice_id).order_by(AuditEntry.id)
    )
    return InvoiceDetail(
        **InvoiceSummary.model_validate(row).model_dump(),
        revision=row.revision,
        pages=[
            PageInfo.model_validate({**page, "words": None})
            for page in (document.data["pages"] if document else [])
        ],
        extraction=extraction,
        findings=ordered(load_results(run)) if run else [],
        note=run.note if run else None,
        note_author=run.note_author if run else None,
        order=records.order if records else None,
        receipts=records.receipts if records else [],
        line_matches=[line.order_line_no for line in AuditContext(extraction, records).line_matches]
        if extraction and records
        else [],
        history=[HistoryEntry.model_validate(entry, from_attributes=True) for entry in history],
        next_waiting=db.scalar(
            select(InvoiceRow.id)
            .where(InvoiceRow.status == "needs_review", InvoiceRow.id != invoice_id)
            .order_by(InvoiceRow.at_risk.desc(), InvoiceRow.uploaded_at.desc(), InvoiceRow.id)
            .limit(1)
        ),
    )


@router.get("/{invoice_id}/pages/{number}", response_class=FileResponse)
def page_image(
    invoice_id: uuid.UUID, number: int, db: Db, _: CurrentUser, state: State
) -> FileResponse:
    """A picture made by us. The browser never opens the supplier's own file."""
    path = state.files.page(_find(db, invoice_id).sha256, number)
    if not path.exists():
        raise ApiError(404, "not_found", "There is no such page.")
    headers = {"Cache-Control": "private, max-age=86400, immutable"}
    return FileResponse(path, media_type="image/png", headers=headers)


@router.get("/{invoice_id}/original", response_class=FileResponse)
def original(invoice_id: uuid.UUID, db: Db, _: CurrentUser, state: State) -> FileResponse:
    row = _find(db, invoice_id)
    return FileResponse(
        state.files.original(row.sha256),
        media_type="application/octet-stream",
        filename=row.file_name,  # sends Content-Disposition: attachment
    )


@router.post("/{invoice_id}/decisions", status_code=202)
def decision(
    invoice_id: uuid.UUID, body: DecisionRequest, db: Db, user: CurrentUser
) -> DecisionAnswer:
    """Only a signed-in person can reach this. The MCP server has no tool for it."""
    version = decide(
        db,
        invoice_id,
        ReviewRequest(body.action, body.expected_version, body.reason, body.corrections),
        actor(user),
    )
    return DecisionAnswer(version=version)
