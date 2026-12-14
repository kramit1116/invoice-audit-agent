"""The FastAPI application."""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import REGISTRY, Counter, Histogram

from invoice_audit.api.deps import AppState
from invoice_audit.api.errors import install_error_handlers
from invoice_audit.api.live import EventHub
from invoice_audit.api.routes import admin, auth, invoices, system
from invoice_audit.api.schemas import Problem
from invoice_audit.db.session import make_engine, make_sessions, plain_url
from invoice_audit.settings import Settings, get_settings
from invoice_audit.storage import FileStore
from invoice_audit.telemetry import configure_logging, configure_tracing

log = structlog.get_logger()
REQUESTS = Counter("invoice_audit_http_requests_total", "Requests", ["method", "route", "status"])
LATENCY = Histogram("invoice_audit_http_seconds", "Time to answer a request", ["method", "route"])
_SAFE = {"GET", "HEAD", "OPTIONS"}
_QUIET = {"/healthz", "/readyz", "/metrics"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, as_json=settings.log_json)
    configure_tracing("invoice-audit-api", settings.otlp_endpoint)
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    hub = EventHub(plain_url(settings.database_url))
    collector = system.QueueCollector(sessions)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        hub.start()
        REGISTRY.register(collector)
        try:
            yield
        finally:
            REGISTRY.unregister(collector)
            await hub.stop()
            engine.dispose()

    errors: dict[int | str, dict[str, Any]] = {
        code: {"model": Problem} for code in (401, 403, 404, 409, 422)
    }
    app = FastAPI(title="Invoice audit", lifespan=lifespan, responses=errors)
    app.state.services = AppState(settings, sessions, FileStore(settings.storage_dir))
    app.state.hub = hub
    install_error_handlers(app)
    for router in (auth.router, invoices.router, admin.router, system.router):
        app.include_router(router)

    @app.middleware("http")
    async def guard_and_measure(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse changes asked for by another website, then log and time the request."""
        origin = request.headers.get("origin")
        if request.method not in _SAFE and origin and origin not in settings.allowed_origins:
            return JSONResponse(
                {"code": "wrong_origin", "message": "This request came from another site."}, 403
            )
        started = time.monotonic()
        response = await call_next(request)
        seconds = time.monotonic() - started
        route = getattr(request.scope.get("route"), "path", "unmatched")
        REQUESTS.labels(request.method, route, response.status_code).inc()
        if route != "/api/events":
            LATENCY.labels(request.method, route).observe(seconds)
        if route not in _QUIET:
            log.info(
                "request",
                method=request.method,
                route=route,
                status=response.status_code,
                ms=round(seconds * 1000),
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
    return app
