"""A missing date or number must never be a way round the duplicate check."""

import random

import pytest

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.engine import run_rules
from invoice_audit.audit.lookup import RecordSet, find_records
from invoice_audit.domain.findings import Code
from invoice_audit.domain.invoice import Extraction, FieldStatus
from invoice_audit.domain.records import PastInvoice, Records
from invoice_audit.evals.oracle import perfect_reading
from invoice_audit.synth.layouts import LAYOUTS
from invoice_audit.synth.world import CaseFactory


def paid_before() -> tuple[Extraction, Records]:
    """A clean invoice, and a register that already holds an exact copy of it."""
    case = CaseFactory(seed=7, prefix="gap").make()
    _, printed = LAYOUTS["train"]["modern"](case.bill, random.Random(1), [])
    extraction = perfect_reading(printed)
    invoice = extraction.invoice
    records = find_records(invoice, RecordSet(case.records))
    records.past_invoices = [
        PastInvoice(
            id="earlier",
            supplier_gstin=invoice.supplier_gstin,
            invoice_number=invoice.invoice_number,
            invoice_date=invoice.invoice_date,
            grand_total=invoice.grand_total,
            order_number=invoice.po_number,
        )
    ]
    return extraction, records


def duplicate_codes(extraction: Extraction, records: Records) -> set[Code]:
    results = run_rules(AuditContext(extraction, records))
    found = {finding.code for group in results.values() for finding in group}
    return found & {Code.DUPLICATE_EXACT, Code.DUPLICATE_LIKELY}


def test_the_exact_copy_is_found_when_nothing_is_missing() -> None:
    assert duplicate_codes(*paid_before()) == {Code.DUPLICATE_EXACT}


def test_a_copy_with_no_date_is_still_a_likely_duplicate() -> None:
    extraction, records = paid_before()
    extraction.invoice.invoice_date = None
    assert duplicate_codes(extraction, records) == {Code.DUPLICATE_LIKELY}


def test_a_copy_with_no_number_is_found_by_total_order_and_date() -> None:
    extraction, records = paid_before()
    extraction.invoice.invoice_number = None
    assert duplicate_codes(extraction, records) == {Code.DUPLICATE_LIKELY}


def test_a_past_invoice_with_no_date_does_not_hide_the_repeat() -> None:
    extraction, records = paid_before()
    records.past_invoices[0].invoice_date = None
    assert duplicate_codes(extraction, records) == {Code.DUPLICATE_LIKELY}


@pytest.mark.parametrize("field", ["invoice_date", "invoice_number", "grand_total"])
def test_a_field_cleared_by_a_correction_is_reported_as_unread(field: str) -> None:
    extraction, records = paid_before()
    setattr(extraction.invoice, field, None)
    extraction.fields[field].status = FieldStatus.CORRECTED
    results = run_rules(AuditContext(extraction, records))
    unread = [f for group in results.values() for f in group if f.code == Code.FIELD_UNCERTAIN]
    assert unread
    assert field in unread[0].fields


@pytest.mark.parametrize(
    ("round_off", "flagged"), [(50, False), (51, True), (99, True), (-99, True)]
)
def test_round_off_limit_is_fifty_paise(round_off: int, flagged: bool) -> None:
    extraction, records = paid_before()
    invoice = extraction.invoice
    invoice.round_off = round_off
    invoice.grand_total = (invoice.grand_total or 0) + round_off - (invoice.round_off or 0)
    results = run_rules(AuditContext(extraction, records))
    titles = [f.title for group in results.values() for f in group if "Round-off" in f.title]
    assert bool(titles) is flagged
