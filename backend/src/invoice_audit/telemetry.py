"""Logs, traces and metrics. Document text, passwords and keys never go into any of them."""

import logging
import re
import sys
from collections.abc import MutableMapping
from typing import Any

import structlog
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import Counter, Histogram

tracer = trace.get_tracer("invoice_audit")

JOBS = Counter("invoice_audit_jobs_total", "Jobs finished by the worker", ["outcome"])
STEP_SECONDS = Histogram(
    "invoice_audit_step_seconds",
    "Time spent in each workflow step",
    ["step"],
    buckets=(0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10, 20, 40, 80, 160),
)
FINDINGS = Counter("invoice_audit_findings_total", "Findings reported", ["code"])
MODEL_SECONDS = Histogram(
    "invoice_audit_model_seconds",
    "Time spent waiting for a model",
    ["provider"],
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 80, 160),
)
MODEL_TOKENS = Counter("invoice_audit_model_tokens_total", "Model tokens", ["provider", "kind"])
DECISIONS = Counter("invoice_audit_decisions_total", "Decisions by reviewers", ["action"])

_SECRET_NAME = re.compile(r"password|secret|token|api[_-]?key|authorization|cookie", re.IGNORECASE)
_SECRET_VALUE = re.compile(
    r"sk-ant-[\w-]+|(?<=://)[^/\s:@]+:[^@\s]+(?=@)|(?i:bearer)\s+[\w.~+/=-]+"
)


def redact(value: Any) -> Any:
    """Replace anything that looks like a credential, however deep it is."""
    if isinstance(value, str):
        return _SECRET_VALUE.sub("[redacted]", value)
    if isinstance(value, dict):
        return {
            key: "[redacted]" if _is_secret_name(str(key)) and item else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    return value


def _is_secret_name(name: str) -> bool:
    return bool(_SECRET_NAME.search(name)) and not name.endswith(("_tokens", "token_count"))


def _redact_event(_: Any, __: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    cleaned: dict[str, Any] = redact(dict(event))
    return cleaned


def _add_trace_id(_: Any, __: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    span = trace.get_current_span().get_span_context()
    if span.is_valid:
        event["trace_id"] = f"{span.trace_id:032x}"
    return event


def configure_logging(level: str = "INFO", *, as_json: bool = True) -> None:
    """One format for our own events and for messages from libraries."""
    shared: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_trace_id,
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
    renderer: Any = (
        structlog.processors.JSONRenderer() if as_json else structlog.dev.ConsoleRenderer()
    )
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.format_exc_info,
                _redact_event,
                renderer,
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("httpx").setLevel("WARNING")  # it logs every request URL


def configure_tracing(service: str, endpoint: str | None) -> None:
    """Without an endpoint, spans are created but go nowhere."""
    if endpoint is None:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


def current_trace_parent() -> str | None:
    carrier: dict[str, str] = {}
    TraceContextTextMapPropagator().inject(carrier)
    return carrier.get("traceparent")


def context_from(trace_parent: str | None) -> Any:
    """Lets the worker's spans join the trace of the request that queued the job."""
    if trace_parent is None:
        return None
    return TraceContextTextMapPropagator().extract({"traceparent": trace_parent})
