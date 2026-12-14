"""Re-running only the affected rules must give the same answer as running all of them."""

import random
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.engine import (
    affected_rules,
    changed_records,
    money_at_risk,
    rerun,
    run_rules,
)
from invoice_audit.audit.lookup import RecordSet, find_records
from invoice_audit.domain.findings import Code, Finding, Severity
from invoice_audit.evals.oracle import perfect_reading
from invoice_audit.synth.errors import INJECTORS, inject
from invoice_audit.synth.layouts import LAYOUTS
from invoice_audit.synth.world import CaseFactory

CHANGES: dict[str, list[object]] = {
    "supplier_gstin": ["27AAPFU0939F1ZV", None],
    "buyer_gstin": ["27AAPFU0939F1ZV", None],
    "invoice_number": ["X-1", "A-NUMBER-THAT-IS-TOO-LONG", None],
    "po_number": ["TPL/PO/25-26/9999", None],
    "place_of_supply": ["33", "29", None],
    "grand_total": [1_00, None],
    "taxable_total": [1_00, None],
    "cgst_amount": [1_00, None],
    "igst_amount": [1_00, None],
    "round_off": [50_00, None],
    "lines.0.quantity": [Decimal(1), Decimal(99999), None],
    "lines.0.unit_price_paise": [Decimal(1), Decimal(99999999), None],
    "lines.0.taxable_value": [1_00, None],
    "lines.0.gst_rate": [Decimal(3), None],
    "lines.0.hsn": ["0101", None],
    "lines.0.description": ["Something else entirely", None],
}


@settings(max_examples=250, deadline=None)
@given(
    seed=st.integers(0, 10_000),
    code=st.sampled_from(list(INJECTORS)),
    changes=st.lists(
        st.sampled_from([(path, value) for path, values in CHANGES.items() for value in values]),
        min_size=1,
        max_size=3,
    ),
)
def test_partial_rerun_equals_full_run(
    seed: int, code: Code, changes: list[tuple[str, object]]
) -> None:
    factory = CaseFactory(seed, "prop")
    rng = random.Random(seed)
    case = inject(factory.make(), (code,), rng, factory)
    _, printed = LAYOUTS["train"]["ledger"](case.bill, rng, [])
    source = RecordSet(case.records)

    before = perfect_reading(printed)
    records = find_records(before.invoice, source)
    results = run_rules(AuditContext(before, records))

    after = before.model_copy(deep=True)
    for path, value in changes:
        *parents, name = path.split(".")
        target = after.invoice.lines[int(parents[1])] if parents else after.invoice
        setattr(target, name, value)
    new_records = find_records(after.invoice, source)
    paths = [path.replace("unit_price_paise", "unit_price") for path, _ in changes]
    changed = {*paths, *changed_records(records, new_records)}
    ctx = AuditContext(after, new_records)

    merged, _ = rerun(ctx, results, changed)
    assert merged == run_rules(ctx)


def test_correcting_a_description_leaves_tax_rules_alone() -> None:
    names = affected_rules({"lines.2.description"})
    assert "items_were_ordered" in names
    assert "price_is_within_order" in names
    assert "supplier_gstin_is_valid" not in names
    assert "tax_type_matches_place_of_supply" not in names


def test_nothing_changed_means_nothing_to_run() -> None:
    assert affected_rules(set()) == []


def finding(amount: int, overlap: str | None, code: Code = Code.LINE_MATH) -> Finding:
    return Finding(
        code=code,
        severity=Severity.HIGH,
        title="t",
        detail="d",
        amount_at_risk=amount,
        overlap=overlap,
    )


@pytest.mark.parametrize(
    ("findings", "total", "expected"),
    [
        ([], 1000, 0),
        ([finding(100, "line.0.quantity"), finding(60, "line.0.quantity")], 1000, 100),
        ([finding(100, "line.0.quantity"), finding(60, "line.0.price")], 1000, 160),
        ([finding(1000, "whole"), finding(60, "line.0.price")], 1000, 1000),
        ([finding(180, "tax"), finding(50, "tax.rate.0")], 1000, 180),
        ([finding(20, "tax.amount"), finding(50, "tax.rate.0")], 1000, 70),
        ([finding(900, "line.0.item"), finding(900, "line.1.item")], 1000, 1000),
    ],
)
def test_money_at_risk_counts_the_same_money_once(
    findings: list[Finding], total: int, expected: int
) -> None:
    assert money_at_risk(findings, total) == expected
