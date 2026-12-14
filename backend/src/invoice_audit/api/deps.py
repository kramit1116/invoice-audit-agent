"""Things the routes need: settings, database, files and the signed-in person."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from invoice_audit.api.errors import ApiError
from invoice_audit.db.models import User
from invoice_audit.db.session import Sessions
from invoice_audit.documents.limits import Limits
from invoice_audit.services.auth import session_user
from invoice_audit.services.intake import Actor
from invoice_audit.settings import Settings
from invoice_audit.storage import FileStore

COOKIE = "invoice_audit_session"


@dataclass(slots=True)
class AppState:
    settings: Settings
    sessions: Sessions
    files: FileStore

    @property
    def limits(self) -> Limits:
        return Limits(
            max_bytes=self.settings.max_upload_mb * 1024 * 1024, max_pages=self.settings.max_pages
        )


def app_state(request: Request) -> AppState:
    state: AppState = request.app.state.services
    return state


State = Annotated[AppState, Depends(app_state)]


def database(state: State) -> Iterator[Session]:
    """One transaction per request. It commits when the route returns and rolls back on an error."""
    with state.sessions.begin() as db:
        yield db


# "function" scope: commit before the answer is sent, so a client never sees "ok" for lost work.
Db = Annotated[Session, Depends(database, scope="function")]


def signed_in(request: Request, db: Db) -> User:
    token = request.cookies.get(COOKIE)
    user = session_user(db, token) if token else None
    if user is None:
        raise ApiError(401, "signed_out", "Please sign in.")
    return user


CurrentUser = Annotated[User, Depends(signed_in)]


def admin_only(user: CurrentUser) -> User:
    if user.role != "admin":
        raise ApiError(403, "not_allowed", "Only an administrator can do this.")
    return user


Admin = Annotated[User, Depends(admin_only)]


def actor(user: User) -> Actor:
    return Actor(user.id, user.email)
