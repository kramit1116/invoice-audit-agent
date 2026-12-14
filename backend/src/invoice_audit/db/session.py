"""Engine and schema setup."""

from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

Sessions = sessionmaker[Session]


def make_engine(url: str) -> Engine:
    return create_engine(
        url,
        pool_size=10,
        max_overflow=5,
        pool_pre_ping=True,
        connect_args={"application_name": "invoice-audit"},
    )


def make_sessions(engine: Engine) -> Sessions:
    return sessionmaker(engine, expire_on_commit=False)


def plain_url(url: str) -> str:
    """psycopg does not know SQLAlchemy's driver suffix."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def migrate(owner_url: str) -> None:
    """Create or update all tables, including the ones LangGraph keeps its checkpoints in."""
    config = Config()
    config.set_main_option("script_location", "invoice_audit:db/migrations")
    config.set_main_option("path_separator", "os")
    config.set_main_option("sqlalchemy.url", owner_url.replace("%", "%%"))
    command.upgrade(config, "head")
    with PostgresSaver.from_conn_string(plain_url(owner_url)) as saver:
        saver.setup()
