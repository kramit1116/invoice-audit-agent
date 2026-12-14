"""Build the reader named on the command line."""

import os
from pathlib import Path
from typing import Any

from invoice_audit.extraction.llama import LlamaProvider
from invoice_audit.extraction.model_reader import PROMPT_VERSION
from invoice_audit.extraction.readers import CascadeReader, ModelReader, Reader, RulesReader
from invoice_audit.extraction.recording import RecordedProvider

READERS = ("perfect", "rules", "local", "cascade")


def make_reader(kind: str, recordings: Path) -> tuple[Reader | None, dict[str, Any]]:
    """Returns the reader and details for the report. None means perfect reading."""
    if kind == "perfect":
        return None, {}
    if kind == "rules":
        return RulesReader(), {}
    if kind not in READERS:
        raise SystemExit(f"unknown reader {kind!r}; choose one of {', '.join(READERS)}")
    model = os.environ.get("LOCAL_MODEL", "Qwen3.5-2B-Q4_K_M")
    url = os.environ.get("LOCAL_MODEL_URL", "http://127.0.0.1:8091")
    live = LlamaProvider(url, model)
    provider = RecordedProvider(live.name, recordings / f"{model}.jsonl", live)
    details = {
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "model_hardware": os.environ.get("LOCAL_MODEL_HARDWARE", "not stated"),
    }
    return (ModelReader if kind == "local" else CascadeReader)(provider), details
