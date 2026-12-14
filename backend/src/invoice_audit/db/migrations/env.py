"""Alembic entry point. The URL comes from the caller, never from a file."""

from alembic import context
from sqlalchemy import create_engine

from invoice_audit.db.models import Base

config = context.config


def run() -> None:
    url = config.get_main_option("sqlalchemy.url") or context.get_x_argument(
        as_dictionary=True
    ).get("url")
    if not url:
        raise RuntimeError("no database URL: use `invoice-audit migrate` or -x url=...")
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


run()
