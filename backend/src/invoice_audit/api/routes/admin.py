"""For administrators: accounts, failed invoices and the audit log."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError

from invoice_audit.api.deps import Admin, Db, actor
from invoice_audit.api.errors import ApiError
from invoice_audit.api.schemas import (
    AuditLogPage,
    AuditLogRow,
    FailedJob,
    NewUser,
    UserChange,
    UserRow,
)
from invoice_audit.db.models import AuditEntry, InvoiceRow, Job, User
from invoice_audit.services.auth import close_all_sessions, hash_password
from invoice_audit.services.review import requeue

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users")
def users(db: Db, _: Admin) -> list[UserRow]:
    return [UserRow.model_validate(row) for row in db.scalars(select(User).order_by(User.email))]


@router.post("/users", status_code=201)
def add_user(body: NewUser, db: Db, admin: Admin) -> UserRow:
    user = User(
        email=body.email.strip().lower(),
        name=body.name.strip(),
        role=body.role,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        raise ApiError(409, "exists", "There is already an account for this email.") from error
    db.add(
        AuditEntry(
            actor_id=admin.id,
            actor=admin.email,
            action="user_added",
            details={"email": user.email, "role": user.role},
        )
    )
    db.refresh(user)
    return UserRow.model_validate(user)


@router.patch("/users/{user_id}")
def change_user(user_id: uuid.UUID, body: UserChange, db: Db, admin: Admin) -> UserRow:
    """Switching an account off also ends its sessions at once."""
    user = db.get(User, user_id)
    if user is None:
        raise ApiError(404, "not_found", "There is no such account.")
    if user.id == admin.id and not body.active:
        raise ApiError(422, "own_account", "You cannot switch off your own account.")
    user.active = body.active
    if not body.active:
        close_all_sessions(db, user)
    db.add(
        AuditEntry(
            actor_id=admin.id,
            actor=admin.email,
            action="user_enabled" if body.active else "user_disabled",
            details={"email": user.email},
        )
    )
    return UserRow.model_validate(user)


@router.get("/failed")
def failed(db: Db, _: Admin) -> list[FailedJob]:
    rows = db.execute(
        select(Job, InvoiceRow)
        .join(InvoiceRow, InvoiceRow.id == Job.invoice_id)
        .where(Job.status == "dead", InvoiceRow.status == "failed")
        .ext(distinct_on(Job.invoice_id))
        .order_by(Job.invoice_id, Job.created_at.desc())
    )
    return [
        FailedJob(
            invoice_id=invoice.id,
            file_name=invoice.file_name,
            attempts=job.attempts,
            error=job.last_error,
            problem=invoice.problem,
            failed_at=job.finished_at,
        )
        for job, invoice in rows
    ]


@router.post("/failed/{invoice_id}/retry", status_code=202)
def retry(invoice_id: uuid.UUID, db: Db, admin: Admin) -> None:
    requeue(db, invoice_id, actor(admin))


@router.get("/audit-log")
def audit_log(
    db: Db,
    _: Admin,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditLogPage:
    """Newest first. `before` continues from the last id of the previous page."""
    query = select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit)
    if before is not None:
        query = query.where(AuditEntry.id < before)
    rows = [AuditLogRow.model_validate(row, from_attributes=True) for row in db.scalars(query)]
    return AuditLogPage(items=rows, next_before=rows[-1].id if len(rows) == limit else None)
