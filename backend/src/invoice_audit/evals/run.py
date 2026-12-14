"""Run one reader over one split and write the numbers to results/."""

import json
import os
import platform
import subprocess
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.engine import money_at_risk, ordered, run_rules
from invoice_audit.audit.lookup import RecordSet, find_records
from invoice_audit.documents.layout import document_lines
from invoice_audit.documents.model import Document
from invoice_audit.documents.reader import read_document
from invoice_audit.domain.findings import Code
from invoice_audit.domain.invoice import Extraction
from invoice_audit.evals.metrics import Outcome, audit_metrics, reading_metrics, speed_metrics
from invoice_audit.evals.oracle import perfect_reading
from invoice_audit.evals.scoring import ReadingScore
from invoice_audit.extraction.readers import Reader, Reading
from invoice_audit.synth.dataset import Sample


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    document: Document
    seconds: float


def parse_all(
    samples: Sequence[Sample], root: Path, cache: Path, workers: int
) -> list[ParsedDocument]:
    """Parsing does not depend on the reader, so its result is kept between runs."""
    cache.mkdir(parents=True, exist_ok=True)

    def parse(sample: Sample) -> ParsedDocument:
        path = cache / f"{sample.id}.json"
        if path.exists():
            stored = json.loads(path.read_text("utf-8"))
            return ParsedDocument(Document.model_validate(stored["document"]), stored["seconds"])
        started = time.monotonic()
        document = read_document(root / sample.file, cache / "pages" / sample.id)
        seconds = round(time.monotonic() - started, 3)
        path.write_text(
            json.dumps({"seconds": seconds, "document": document.model_dump(mode="json")}), "utf-8"
        )
        return ParsedDocument(document, seconds)

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(parse, samples))


def evaluate_one(sample: Sample, parsed: ParsedDocument, reader: Reader | None) -> tuple[
    Outcome, Extraction
]:  # fmt: skip
    lines = document_lines(parsed.document)
    reading = reader.read(lines) if reader else Reading(perfect_reading(sample.printed))
    extraction = reading.extraction
    records = find_records(extraction.invoice, RecordSet(sample.company_records))
    context = AuditContext(extraction, records, tuple(line.text for line in lines))
    findings = ordered(run_rules(context))
    outcome = Outcome(
        sample_id=sample.id,
        layout=sample.layout,
        scanned=sample.scanned,
        expected={Code(str(label["code"])): int(str(label["amount"])) for label in sample.labels},
        findings=findings,
        at_risk=money_at_risk(findings, extraction.invoice.grand_total),
        all_fields_right=False,
        parse_seconds=parsed.seconds,
        calls=reading.calls,
    )
    return outcome, extraction


def evaluate(
    samples: Sequence[Sample], parsed: Sequence[ParsedDocument], reader: Reader | None
) -> dict[str, Any]:
    scores = {"all": ReadingScore(), "digital": ReadingScore(), "scanned": ReadingScore()}
    outcomes = []
    for sample, document in zip(samples, parsed, strict=True):
        outcome, extraction = evaluate_one(sample, document, reader)
        scores["all"].add(sample.printed, extraction.invoice)
        outcome.all_fields_right = scores["scanned" if sample.scanned else "digital"].add(
            sample.printed, extraction.invoice
        )
        outcomes.append(outcome)
    groups = {
        "all": outcomes,
        "digital": [outcome for outcome in outcomes if not outcome.scanned],
        "scanned": [outcome for outcome in outcomes if outcome.scanned],
    }
    return {
        "audit": {name: audit_metrics(group) for name, group in groups.items() if group},
        "reading": {
            name: reading_metrics(score) for name, score in scores.items() if score.documents
        },
        "speed": speed_metrics(outcomes),
        "samples": [_row(outcome) for outcome in outcomes],
    }


def _row(outcome: Outcome) -> dict[str, Any]:
    return {
        "id": outcome.sample_id,
        "layout": outcome.layout,
        "scanned": outcome.scanned,
        "expected": sorted(outcome.expected),
        "reported": sorted(outcome.reported),
        "needs_manual_reading": outcome.asks_for_help,
        "all_fields_right": outcome.all_fields_right,
        "model_seconds": round(sum(call.seconds for call in outcome.calls), 2),
    }


def run_information(**extra: Any) -> dict[str, Any]:
    def output(*command: str) -> str:
        try:
            done = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603
        except (OSError, subprocess.CalledProcessError):
            return "unknown"
        return done.stdout.strip().splitlines()[0] if done.stdout.strip() else ""

    return {
        "date": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "commit": output("git", "rev-parse", "--short", "HEAD"),
        "uncommitted_changes": bool(output("git", "status", "--porcelain", "--", "src")),
        "cpu": _cpu_name(),
        "threads": os.cpu_count(),
        "python": platform.python_version(),
        "tesseract": output("tesseract", "--version"),
        **extra,
    }


def _cpu_name() -> str:
    try:
        text = Path("/proc/cpuinfo").read_text("utf-8")
    except OSError:
        return platform.processor()
    return next(
        (line.split(":", 1)[1].strip() for line in text.splitlines() if "model name" in line), ""
    )
