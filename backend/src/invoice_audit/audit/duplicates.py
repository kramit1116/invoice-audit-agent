"""Find earlier invoices that look like this one."""

import re
from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from invoice_audit.audit.context import AuditContext, financial_year
from invoice_audit.domain.invoice import Invoice
from invoice_audit.domain.records import PastInvoice


@dataclass(frozen=True, slots=True)
class Duplicate:
    past: PastInvoice
    exact: bool
    reasons: tuple[str, ...]


_SAME_EVENT_DAYS = 3
_LOOK_ALIKES = str.maketrans("OQILSBZG", "00115826")


def normalise_number(number: str) -> str:
    """'KS/25-26/0042' and 'KS-25-26-42' become the same string.

    Characters that a scan or a person mixes up (O and 0, I and 1) count as the same.
    """
    parts = re.findall(r"[A-Z]+|\d+", number.upper().translate(_LOOK_ALIKES))
    return ".".join(part.lstrip("0") or "0" if part.isdigit() else part for part in parts)


def _number_was_altered(ours: str, theirs: str, days: int) -> bool:
    """True for a changed separator, an added suffix or two swapped characters.

    Two consecutive serial numbers are also one character apart, so a different digit in the same
    place does not count: regular suppliers send many invoices that differ in exactly that way.
    """
    left, right = re.sub(r"[^A-Z0-9]", "", ours.upper()), re.sub(r"[^A-Z0-9]", "", theirs.upper())
    if left == right:
        return True
    short, long = sorted((left, right), key=len)
    if long.startswith(short) and re.fullmatch(r"[A-Z]{1,4}\d?", long[len(short) :]):
        return True
    # 1267 and 1276 can be two honest invoices nine apart, so a swap needs a date that agrees.
    swapped = sorted(left) == sorted(right) and Levenshtein.distance(left, right) == 2
    return swapped and days <= _SAME_EVENT_DAYS


def find_duplicates(ctx: AuditContext) -> list[Duplicate]:
    inv = ctx.invoice
    if inv.invoice_number is None:
        return []
    found = [dup for past in ctx.records.past_invoices if (dup := _compare(ctx, inv, past))]
    return sorted(found, key=lambda dup: (not dup.exact, dup.past.id))


def _compare(ctx: AuditContext, inv: Invoice, past: PastInvoice) -> Duplicate | None:
    if inv.invoice_number is None or past.invoice_number is None:
        return None
    same_year = (
        inv.invoice_date is not None
        and past.invoice_date is not None
        and financial_year(inv.invoice_date) == financial_year(past.invoice_date)
    )
    if normalise_number(inv.invoice_number) == normalise_number(past.invoice_number) and same_year:
        return Duplicate(
            past, True, ("same supplier", "same invoice number", "same financial year")
        )

    if inv.invoice_date is None or past.invoice_date is None:
        return None
    days = abs((inv.invoice_date - past.invoice_date).days)
    same_total = (
        inv.grand_total is not None
        and past.grand_total is not None
        and abs(inv.grand_total - past.grand_total) <= ctx.tolerances.amount_paise
    )
    if not same_total or days > ctx.tolerances.duplicate_days:
        return None
    reasons = ["same supplier", "same total"]
    altered = _number_was_altered(inv.invoice_number, past.invoice_number, days)
    if altered:
        reasons.append(f"number differs only slightly ({past.invoice_number})")
    same_order = inv.po_number is not None and inv.po_number == past.order_number
    if same_order:
        reasons.append("same purchase order")
    reasons.append("same date" if days == 0 else f"dated {days} days apart")
    if altered or (same_order and days <= _SAME_EVENT_DAYS):
        return Duplicate(past, False, tuple(reasons))
    return None
