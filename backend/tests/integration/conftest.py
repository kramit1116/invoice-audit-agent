"""A fresh database for the test run. Needs a Postgres where TEST_DATABASE_URL is a superuser."""

import os
import random
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import Engine, create_engine, make_url, select

from invoice_audit.db.models import InvoiceRow, User
from invoice_audit.db.records import import_records
from invoice_audit.db.session import Sessions, make_engine, make_sessions, migrate, plain_url
from invoice_audit.documents.limits import Limits
from invoice_audit.extraction.readers import Reader, RulesReader
from invoice_audit.services.intake import Actor, receive
from invoice_audit.storage import FileStore
from invoice_audit.synth.bill import Case
from invoice_audit.synth.layouts import LAYOUTS
from invoice_audit.workflow.worker import Worker, WorkerConfig

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "integration" in Path(str(item.fspath)).parts:
            item.add_marker(pytest.mark.integration)
            if ADMIN_URL is None:
                item.add_marker(pytest.mark.skip(reason="TEST_DATABASE_URL is not set"))


@dataclass(frozen=True)
class Urls:
    owner: str
    app: str
    mcp: str


@pytest.fixture(scope="session")
def urls() -> Iterator[Urls]:
    assert ADMIN_URL is not None
    name = f"test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(plain_url(ADMIN_URL), autocommit=True) as admin:
        for role in ("audit_app", "audit_mcp"):
            exists = admin.execute("select 1 from pg_roles where rolname = %s", [role]).fetchone()
            if not exists:
                admin.execute(f"create role {role} login")
        admin.execute("alter role audit_app password 'app'")
        admin.execute("alter role audit_mcp password 'mcp'")
        admin.execute("alter role audit_mcp set default_transaction_read_only = on")
        admin.execute(f"create database {name}")
    base = make_url(ADMIN_URL).set(database=name)

    def url(user: str | None = None, password: str | None = None) -> str:
        target = base.set(username=user, password=password) if user else base
        return target.render_as_string(hide_password=False)

    result = Urls(url(), url("audit_app", "app"), url("audit_mcp", "mcp"))
    migrate(result.owner)
    yield result
    with psycopg.connect(plain_url(ADMIN_URL), autocommit=True) as admin:
        admin.execute(f"drop database {name} with (force)")


@pytest.fixture(scope="session")
def engine(urls: Urls) -> Iterator[Engine]:
    engine = make_engine(urls.app)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(engine: Engine, urls: Urls) -> Sessions:
    """Empty tables for every test. Triggers are off for this, because the audit log refuses."""
    owner = create_engine(urls.owner)
    with owner.begin() as connection:
        connection.exec_driver_sql("set session_replication_role = replica")
        tables = connection.exec_driver_sql(
            "select string_agg(quote_ident(tablename), ', ') from pg_tables "
            "where schemaname = 'public' and tablename not in "
            "('alembic_version', 'checkpoint_migrations')"
        ).scalar_one()
        connection.exec_driver_sql(f"truncate {tables} restart identity cascade")
    owner.dispose()
    return make_sessions(engine)


@pytest.fixture
def files(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "storage")


@pytest.fixture(scope="session")
def checkpointer(urls: Urls) -> Iterator[PostgresSaver]:
    with ConnectionPool(
        plain_url(urls.app),
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        max_size=4,
        open=True,
    ) as pool:
        yield PostgresSaver(pool)  # type: ignore[arg-type]


@dataclass
class World:
    """The pieces a test needs to send an invoice through the system."""

    sessions: Sessions
    files: FileStore
    checkpointer: PostgresSaver
    reviewer: Actor
    urls: Urls
    reader: Reader = field(default_factory=RulesReader)

    def worker(self, **changes: object) -> Worker:
        options: dict[str, object] = {
            "sessions": self.sessions,
            "checkpointer": self.checkpointer,
            "files": self.files,
            "reader": self.reader,
            "limits": Limits(),
            "retry_seconds": 0.0,
        }
        return Worker(WorkerConfig(**(options | changes)))  # type: ignore[arg-type]

    def upload(self, case: Case, layout: str = "modern", seed: int = 1) -> uuid.UUID:
        pdf, _ = LAYOUTS["train"][layout](case.bill, random.Random(seed), [])
        with self.sessions.begin() as db:
            import_records(db, case.records)
            received = receive(db, self.files, Limits(), pdf, f"{case.id}.pdf", self.reviewer)
        return received.invoice_id

    def invoice(self, invoice_id: uuid.UUID) -> InvoiceRow:
        with self.sessions() as db:
            return db.scalars(select(InvoiceRow).where(InvoiceRow.id == invoice_id)).one()


@pytest.fixture
def add_user(sessions: Sessions) -> Callable[..., Actor]:
    def add(email: str = "asha@example.test", role: str = "reviewer") -> Actor:
        with sessions.begin() as db:
            user = User(email=email, name="Test", role=role, password_hash="x")
            db.add(user)
            db.flush()
            return Actor(user.id, user.email)

    return add


@pytest.fixture
def world(
    sessions: Sessions,
    files: FileStore,
    checkpointer: PostgresSaver,
    add_user: Callable[..., Actor],
    urls: Urls,
) -> World:
    return World(sessions, files, checkpointer, add_user(), urls)
