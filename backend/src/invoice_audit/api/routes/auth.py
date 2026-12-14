"""Sign in, sign out, who am I."""

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Request, Response

from invoice_audit.api.deps import COOKIE, CurrentUser, Db, State
from invoice_audit.api.errors import ApiError
from invoice_audit.api.schemas import Login, Me
from invoice_audit.services.auth import check_password, close_session, open_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Throttle:
    """Limits sign-in attempts per address and account, in this process only."""

    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        attempts = self._attempts[key]
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= per_minute:
            return False
        attempts.append(now)
        if len(self._attempts) > 10_000:
            self._attempts.clear()
        return True


_throttle = Throttle()


def _me(user: CurrentUser) -> Me:
    return Me.model_validate(user, from_attributes=True)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Db, state: State) -> Me:
    address = request.client.host if request.client else "unknown"
    key = f"{address}|{body.email.strip().lower()}"
    if not _throttle.allow(key, state.settings.login_attempts_per_minute):
        raise ApiError(429, "too_many_attempts", "Too many attempts. Wait a minute and try again.")
    user = check_password(db, body.email, body.password)
    if user is None:
        raise ApiError(401, "wrong_login", "The email or password is not right.")
    token = open_session(db, user, state.settings.session_hours)
    response.set_cookie(
        COOKIE,
        token,
        max_age=state.settings.session_hours * 3600,
        httponly=True,
        secure=state.settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return _me(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db) -> None:
    if token := request.cookies.get(COOKIE):
        close_session(db, token)
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(user: CurrentUser) -> Me:
    return _me(user)
