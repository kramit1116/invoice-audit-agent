"""Build the reader named on the command line."""

import os
from decimal import Decimal
from pathlib import Path
from typing import Any

from invoice_audit.extraction.anthropic_provider import (
    DEFAULT_MODEL,
    DEFAULT_PRICE,
    AnthropicProvider,
    Budget,
)
from invoice_audit.extraction.llama import LlamaProvider
from invoice_audit.extraction.model_reader import PROMPT_VERSION
from invoice_audit.extraction.readers import CascadeReader, ModelReader, Reader, RulesReader
from invoice_audit.extraction.recording import RecordedProvider

READERS = ("perfect", "rules", "local", "cascade", "claude")


def make_reader(kind: str, recordings: Path) -> tuple[Reader | None, dict[str, Any]]:
    """Returns the reader and details for the report. None means perfect reading."""
    if kind == "perfect":
        return None, {}
    if kind == "rules":
        return RulesReader(), {}
    if kind not in READERS:
        raise SystemExit(f"unknown reader {kind!r}; choose one of {', '.join(READERS)}")
    if kind == "claude":
        return _claude(recordings)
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


def claude_budget() -> Budget:
    """Spending is capped by CLAUDE_MAX_USD, default 3 and never above 3."""
    limit = min(Decimal(os.environ.get("CLAUDE_MAX_USD", "3")), Decimal(3))
    return Budget(
        limit,
        Decimal(os.environ.get("CLAUDE_PRICE_IN_PER_MTOK", str(DEFAULT_PRICE[0]))),
        Decimal(os.environ.get("CLAUDE_PRICE_OUT_PER_MTOK", str(DEFAULT_PRICE[1]))),
    )


def _claude(recordings: Path) -> tuple[Reader, dict[str, Any]]:
    """Needs ANTHROPIC_API_KEY. Spending is capped by CLAUDE_MAX_USD (default 3, never above 3)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("set ANTHROPIC_API_KEY to run the claude reader")
    budget = claude_budget()
    model = os.environ.get("CLAUDE_MODEL", DEFAULT_MODEL)
    live = AnthropicProvider(budget, model)
    provider = RecordedProvider(live.name, recordings / f"{model}.jsonl", live)
    details = {
        "model": live.name,
        "prompt_version": PROMPT_VERSION,
        "budget_usd": str(budget.limit_usd),
    }
    return ModelReader(provider), details
