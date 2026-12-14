"""Run the rules, all of them or only those affected by a change."""

from collections import defaultdict
from collections.abc import Iterable

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.rules import ORDER, PAST, RECEIPTS, RULES, SUPPLIERS, WHOLE
from invoice_audit.domain.findings import Finding, Severity
from invoice_audit.domain.records import Records

_RANK = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}


def field_group(path: str) -> str:
    """'lines.3.quantity' -> 'lines.quantity'. Rules declare groups, not single rows."""
    return ".".join(part for part in path.split(".") if not part.isdigit())


def changed_records(before: Records, after: Records) -> set[str]:
    changed = set()
    if before.order != after.order:
        changed.add(ORDER)
    if before.receipts != after.receipts:
        changed.add(RECEIPTS)
    if before.past_invoices != after.past_invoices:
        changed.add(PAST)
    if before.suppliers != after.suppliers or before.company_gstins != after.company_gstins:
        changed |= {SUPPLIERS, "buyer_gstin"}
    return changed


def affected_rules(changed: Iterable[str]) -> list[str]:
    groups = {field_group(path) for path in changed}
    if "lines" in groups:  # a row was added or removed
        return [rule.name for rule in RULES if "@document" not in rule.reads]
    return [rule.name for rule in RULES if groups and ("*" in rule.reads or rule.reads & groups)]


def run_rules(ctx: AuditContext, only: Iterable[str] | None = None) -> dict[str, list[Finding]]:
    """Findings per rule. Rule names are the keys so that results can be merged later."""
    names = None if only is None else set(only)
    return {
        rule.name: list(rule.check(ctx)) for rule in RULES if names is None or rule.name in names
    }


def rerun(
    ctx: AuditContext, previous: dict[str, list[Finding]], changed: Iterable[str]
) -> tuple[dict[str, list[Finding]], list[str]]:
    """Run only the rules that read something that changed and keep the other results.

    Returns the merged results and the names of the rules that ran.
    """
    names = affected_rules(changed)
    return previous | run_rules(ctx, names), names


def ordered(results: dict[str, list[Finding]]) -> list[Finding]:
    findings = [finding for group in results.values() for finding in group]
    return sorted(findings, key=lambda f: (_RANK[f.severity], -f.amount_at_risk, f.key))


def money_at_risk(findings: Iterable[Finding], grand_total: int | None) -> int:
    """Combine findings without counting the same money twice.

    Findings with the same overlap key describe the same money, so the largest one counts. The
    general 'tax' key covers all tax on the invoice, so it absorbs the narrower 'tax.*' keys. The
    result is never more than the invoice total.
    """
    by_key: dict[str, int] = defaultdict(int)
    loose = 0
    for finding in findings:
        if finding.overlap is None:
            loose += finding.amount_at_risk
        else:
            by_key[finding.overlap] = max(by_key[finding.overlap], finding.amount_at_risk)
    if by_key.get(WHOLE):
        return by_key[WHOLE]
    all_tax = by_key.pop("tax", 0)
    part_tax = sum(by_key.pop(key) for key in list(by_key) if key.startswith("tax."))
    total = loose + max(all_tax, part_tax) + sum(by_key.values())
    return min(total, grand_total) if grand_total else total
