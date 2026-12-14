"""One shape for every error."""

from typing import cast

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from invoice_audit.documents.limits import DocumentRejected
from invoice_audit.extraction.corrections import BadCorrection
from invoice_audit.services.review import (
    AlreadyPaid,
    Conflict,
    MissingForPayment,
    NotFound,
    ReasonNeeded,
)

log = structlog.get_logger()


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field


_KNOWN: dict[type[Exception], tuple[int, str]] = {
    NotFound: (404, "not_found"),
    Conflict: (409, "changed_by_someone_else"),
    AlreadyPaid: (409, "already_paid"),
    MissingForPayment: (422, "missing_for_payment"),
    ReasonNeeded: (422, "reason_needed"),
    DocumentRejected: (422, "file_rejected"),
}


def _answer(status: int, code: str, message: str, field: str | None = None) -> JSONResponse:
    return JSONResponse({"code": code, "message": message, "field": field}, status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    async def api_error(_: Request, error: Exception) -> JSONResponse:
        known = cast(ApiError, error)
        return _answer(known.status, known.code, known.message, known.field)

    async def known_error(_: Request, error: Exception) -> JSONResponse:
        status, code = _KNOWN[type(error)]
        return _answer(status, code, str(error))

    async def bad_correction(_: Request, error: Exception) -> JSONResponse:
        return _answer(422, "bad_value", str(error), cast(BadCorrection, error).path)

    async def bad_request(_: Request, error: Exception) -> JSONResponse:
        first = cast(RequestValidationError, error).errors()[0]
        where = ".".join(str(part) for part in first["loc"][1:])
        return _answer(422, "bad_request", str(first["msg"]), where or None)

    async def http_error(_: Request, error: Exception) -> JSONResponse:
        known = cast(HTTPException, error)
        return _answer(known.status_code, "http_error", str(known.detail))

    async def unexpected(_: Request, error: Exception) -> JSONResponse:
        log.error("unexpected error", error=type(error).__name__)
        return _answer(500, "server_error", "Something went wrong on our side. Please try again.")

    app.add_exception_handler(ApiError, api_error)
    app.add_exception_handler(BadCorrection, bad_correction)
    app.add_exception_handler(RequestValidationError, bad_request)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(Exception, unexpected)
    for kind in _KNOWN:
        app.add_exception_handler(kind, known_error)
