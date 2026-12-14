"""A worker process that stops at a chosen point and waits to be killed.

Run by test_crash.py as `python -m tests.integration.crash_worker <app url> <files> <step> <when>`.
The production code has no hook for this; the step is wrapped here.
"""

import sys
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver

from invoice_audit.db.session import make_engine, make_sessions, plain_url
from invoice_audit.documents.limits import Limits
from invoice_audit.extraction.readers import RulesReader
from invoice_audit.storage import FileStore
from invoice_audit.workflow.steps import Steps
from invoice_audit.workflow.worker import Worker, WorkerConfig


def freeze() -> None:
    sys.stdout.write("frozen\n")
    sys.stdout.flush()
    time.sleep(600)


def main(url: str, files: str, step: str, when: str) -> None:
    original = getattr(Steps, step)

    def wrapped(self: Steps, *args: Any) -> Any:
        if when == "before":
            freeze()
        result = original(self, *args)  # the transaction has been committed here
        freeze()
        return result

    setattr(Steps, step, wrapped)
    with PostgresSaver.from_conn_string(plain_url(url)) as checkpointer:
        Worker(
            WorkerConfig(
                sessions=make_sessions(make_engine(url)),
                checkpointer=checkpointer,
                files=FileStore(Path(files)),
                reader=RulesReader(),
                limits=Limits(),
                lease_seconds=1.0,
            )
        ).run_once()


if __name__ == "__main__":
    main(*sys.argv[1:5])
