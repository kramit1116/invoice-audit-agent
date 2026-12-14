"""Turn per-invoice outcomes into the numbers that get reported."""

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from invoice_audit.domain.findings import Code, Finding
from invoice_audit.evals.scoring import ReadingScore
from invoice_audit.extraction.provider import Completion

# These ask a person to look; they do not accuse the invoice of anything.
NOT_AN_ACCUSATION = {Code.FIELD_UNCERTAIN, Code.INSTRUCTION_TEXT, Code.TAX_RATE_UNCHECKED}


@dataclass(slots=True)
class Outcome:
    sample_id: str
    layout: str
    scanned: bool
    expected: dict[Code, int]  # code -> rupees at risk, in paise
    findings: list[Finding]
    at_risk: int
    all_fields_right: bool
    parse_seconds: float
    calls: list[Completion] = field(default_factory=list)

    @property
    def reported(self) -> set[Code]:
        return {finding.code for finding in self.findings} - NOT_AN_ACCUSATION

    @property
    def asks_for_help(self) -> bool:
        return any(finding.code is Code.FIELD_UNCERTAIN for finding in self.findings)


def share(part: float, whole: float) -> float | None:
    return round(part / whole, 4) if whole else None


def audit_metrics(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    found, missed, silent, wrong = (
        Counter[Code](),
        Counter[Code](),
        Counter[Code](),
        Counter[Code](),
    )
    money_expected = money_found = 0
    for outcome in outcomes:
        for code, amount in outcome.expected.items():
            money_expected += amount
            if code in outcome.reported:
                found[code] += 1
                money_found += amount
            else:
                missed[code] += 1
                silent[code] += not outcome.asks_for_help
        wrong.update(outcome.reported - set(outcome.expected))
    clean = [outcome for outcome in outcomes if not outcome.expected]
    alarms = sum(len(outcome.reported) for outcome in clean)
    codes = sorted(set(found) | set(missed) | set(wrong))
    return {
        "invoices": len(outcomes),
        "clean_invoices": len(clean),
        "errors_expected": sum(found.values()) + sum(missed.values()),
        "recall": share(sum(found.values()), sum(found.values()) + sum(missed.values())),
        "precision": share(sum(found.values()), sum(found.values()) + sum(wrong.values())),
        "silent_misses": sum(silent.values()),
        "false_alarms_per_100_clean": round(100 * alarms / len(clean), 1) if clean else None,
        "clean_invoices_with_a_false_alarm": sum(bool(outcome.reported) for outcome in clean),
        "invoices_sent_for_manual_reading": sum(outcome.asks_for_help for outcome in outcomes),
        "money_at_risk_expected_paise": money_expected,
        "money_at_risk_found_paise": money_found,
        "money_at_risk_found_share": share(money_found, money_expected),
        "by_error": {
            code.value: {
                "expected": found[code] + missed[code],
                "found": found[code],
                "missed_silently": silent[code],
                "false_alarms": wrong[code],
                "recall": share(found[code], found[code] + missed[code]),
                "precision": share(found[code], found[code] + wrong[code]),
            }
            for code in codes
        },
    }


def reading_metrics(score: ReadingScore) -> dict[str, Any]:
    return {
        "invoices": score.documents,
        "fully_correct_invoices": score.perfect,
        "line_items": {
            "precision": round(score.line_precision, 4),
            "recall": round(score.line_recall, 4),
            "f1": round(score.line_f1, 4),
        },
        "fields": {
            name: {
                "accuracy": round(result.accuracy, 4),
                "wrong": result.wrong,
                "missed": result.missed,
            }
            for name, result in sorted(score.fields.items())
        },
    }


def _spread(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(statistics.median(ordered), 2),
        "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 2),
        "max": round(ordered[-1], 2),
    }


def speed_metrics(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    with_model = [outcome for outcome in outcomes if outcome.calls]
    return {
        "parse_seconds_digital": _spread([o.parse_seconds for o in outcomes if not o.scanned]),
        "parse_seconds_scanned": _spread([o.parse_seconds for o in outcomes if o.scanned]),
        "model_seconds": _spread([sum(call.seconds for call in o.calls) for o in with_model]),
        "invoices_that_used_the_model": len(with_model),
        "model_calls": sum(len(outcome.calls) for outcome in with_model),
        "input_tokens": sum(call.input_tokens for o in with_model for call in o.calls),
        "output_tokens": sum(call.output_tokens for o in with_model for call in o.calls),
    }
