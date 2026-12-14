"""With perfect reading, the rules must find exactly the errors that were put in."""

import random

import pytest

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.engine import money_at_risk, ordered, run_rules
from invoice_audit.audit.lookup import RecordSet, find_records
from invoice_audit.domain.findings import Code, Finding
from invoice_audit.evals.oracle import perfect_reading
from invoice_audit.synth.bill import Case
from invoice_audit.synth.errors import INJECTORS, PAIRS, inject
from invoice_audit.synth.layouts import LAYOUTS
from invoice_audit.synth.world import CaseFactory


def audit(case: Case) -> tuple[list[Finding], int]:
    _, printed = LAYOUTS["train"]["modern"](case.bill, random.Random(1), [])
    extraction = perfect_reading(printed)
    records = find_records(extraction.invoice, RecordSet(case.records))
    findings = ordered(run_rules(AuditContext(extraction, records)))
    return findings, money_at_risk(findings, extraction.invoice.grand_total)


def test_correct_invoices_raise_nothing() -> None:
    factory = CaseFactory(seed=101, prefix="clean")
    for _ in range(150):
        case = factory.make()
        findings, at_risk = audit(case)
        assert [finding.code for finding in findings] == [], case.id
        assert at_risk == 0


@pytest.mark.parametrize("code", list(INJECTORS))
def test_each_injected_error_is_found_and_nothing_else(code: Code) -> None:
    factory = CaseFactory(seed=202, prefix="one")
    rng = random.Random(202)
    for _ in range(40):
        case = inject(factory.make(), (code,), rng, factory)
        findings, at_risk = audit(case)
        assert {finding.code for finding in findings} == {code}, case.id
        assert at_risk == pytest.approx(case.at_risk, abs=200), case.id


@pytest.mark.parametrize("pair", PAIRS)
def test_two_errors_are_both_found(pair: tuple[Code, Code]) -> None:
    factory = CaseFactory(seed=303, prefix="two")
    rng = random.Random(303)
    for _ in range(20):
        case = inject(factory.make(), pair, rng, factory)
        findings, at_risk = audit(case)
        assert {finding.code for finding in findings} == set(pair), case.id
        assert at_risk == pytest.approx(case.at_risk, abs=200), case.id
