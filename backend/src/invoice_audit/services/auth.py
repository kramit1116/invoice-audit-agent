"""Passwords and sessions."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session as Db

from invoice_audit.db.models import Session, User

_hasher = PasswordHasher()
# Checked when the account does not exist, so that both cases take the same time.
_NOBODY = _hasher.hash(secrets.token_hex(16))
MIN_PASSWORD = 12


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"A password needs at least {MIN_PASSWORD} characters.")
    return _hasher.hash(password)


def check_password(db: Db, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    try:
        _hasher.verify(user.password_hash if user else _NOBODY, password)
    except VerificationError:
        return None
    return user if user and user.active else None


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: Db, user: User, hours: int) -> str:
    """Returns the token for the cookie. Only its hash is stored."""
    db.execute(delete(Session).where(Session.expires_at < datetime.now(UTC)))
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(hours=hours)
    db.add(Session(token_hash=_digest(token), user_id=user.id, expires_at=expires))
    return token


def session_user(db: Db, token: str) -> User | None:
    return db.scalar(
        select(User)
        .join(Session, Session.user_id == User.id)
        .where(
            Session.token_hash == _digest(token),
            Session.expires_at > datetime.now(UTC),
            User.active,
        )
    )


def close_session(db: Db, token: str) -> None:
    db.execute(delete(Session).where(Session.token_hash == _digest(token)))


def close_all_sessions(db: Db, user: User) -> None:
    db.execute(delete(Session).where(Session.user_id == user.id))
