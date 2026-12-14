"""Wire settings to the running pieces: worker, first accounts and demo data."""

import os
import random
import tempfile
from dataclasses import replace
from pathlib import Path

import structlog
from langgraph.checkpoint.postgres import PostgresSaver
from prometheus_client import start_http_server
from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import select

from invoice_audit.db.models import AuditEntry, InvoiceRow, User
from invoice_audit.db.records import import_records
from invoice_audit.db.session import make_engine, make_sessions, plain_url
from invoice_audit.documents.limits import Limits
from invoice_audit.extraction.cached import CachedProvider
from invoice_audit.extraction.llama import LlamaProvider
from invoice_audit.extraction.provider import Provider
from invoice_audit.extraction.readers import CascadeReader, ModelReader, Reader, RulesReader
from invoice_audit.services.auth import hash_password
from invoice_audit.services.intake import Actor, receive
from invoice_audit.settings import Settings, get_settings
from invoice_audit.storage import FileStore
from invoice_audit.synth.dataset import PLANS, generate
from invoice_audit.telemetry import configure_logging, configure_tracing
from invoice_audit.workflow.worker import Worker, WorkerConfig

log = structlog.get_logger()


def make_provider(settings: Settings) -> Provider | None:
    if settings.reader in {"local", "cascade"}:
        return LlamaProvider(
            settings.local_model_url, settings.local_model, timeout=settings.model_timeout_seconds
        )
    return None


def make_reader(settings: Settings, provider: Provider | None) -> Reader:
    if provider is None:
        return RulesReader()
    return CascadeReader(provider) if settings.reader == "cascade" else ModelReader(provider)


def run_worker() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, as_json=settings.log_json)
    configure_tracing("invoice-audit-worker", settings.otlp_endpoint)
    sessions = make_sessions(make_engine(settings.database_url))
    live = make_provider(settings)
    provider = CachedProvider(sessions, live) if live else None
    start_http_server(settings.worker_metrics_port)
    url = plain_url(settings.database_url)
    with ConnectionPool[Connection[DictRow]](
        url,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        max_size=4,
        open=True,
    ) as pool:
        Worker(
            WorkerConfig(
                sessions=sessions,
                checkpointer=PostgresSaver(pool),
                files=FileStore(settings.storage_dir),
                reader=make_reader(settings, provider),
                limits=Limits(
                    max_bytes=settings.max_upload_mb * 1024 * 1024, max_pages=settings.max_pages
                ),
                note_provider=provider,
                lease_seconds=settings.worker_lease_seconds,
                poll_seconds=settings.worker_poll_seconds,
                max_attempts=settings.job_max_attempts,
                listen_url=url,
            )
        ).run_forever()


def add_user(email: str, name: str, role: str, password: str) -> str:
    sessions = make_sessions(make_engine(get_settings().database_url))
    email = email.strip().lower()
    with sessions.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            return f"{email} already has an account"
        db.add(User(email=email, name=name, role=role, password_hash=hash_password(password)))
        db.add(
            AuditEntry(actor="system", action="user_added", details={"email": email, "role": role})
        )
    return f"added {role} {email}"


def seed(count: int) -> str:
    """Load a mix of clean and faulty synthetic invoices as if a reviewer had uploaded them.

    Accounts are only made when DEMO_PASSWORD is set, so there is no built-in password.
    """
    settings = get_settings()
    password = os.environ.get("DEMO_PASSWORD")
    if not password:
        raise SystemExit("set DEMO_PASSWORD to choose the password of the demo accounts")
    print_lines = [
        add_user("reviewer@example.test", "Asha Nair", "reviewer", password),
        add_user("admin@example.test", "Vikram Rao", "admin", password),
    ]
    sessions = make_sessions(make_engine(settings.database_url))
    with sessions() as db:
        if db.scalar(select(InvoiceRow.id).limit(1)):
            return "\n".join([*print_lines, "invoices are already there, nothing added"])
        user = db.scalars(select(User).where(User.email == "reviewer@example.test")).one()
        actor = Actor(user.id, user.email)
    added = 0
    with tempfile.TemporaryDirectory() as folder:
        plan = replace(PLANS["demo"], count=count)
        samples = list(generate(plan, Path(folder)))
        random.Random(1).shuffle(samples)  # noqa: S311 - demo order only
        for sample in samples:
            data = (Path(folder) / sample.file).read_bytes()
            with sessions.begin() as db:
                import_records(db, sample.company_records)
                name = Path(sample.file).name
                got = receive(db, FileStore(settings.storage_dir), Limits(), data, name, actor)
            added += got.is_new
    return "\n".join([*print_lines, f"added {added} synthetic invoices"])
