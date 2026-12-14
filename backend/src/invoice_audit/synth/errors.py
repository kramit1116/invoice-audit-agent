"""Put known errors into a correct case. Each function returns the label for what it did.

The expected amounts are worked out here, not with the audit rules, so that the evaluation does not
compare the rules with themselves.
"""

import random
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from invoice_audit.domain.findings import Code
from invoice_audit.gst.gstin import check_character
from invoice_audit.gst.rates import load_rates
from invoice_audit.synth.bill import Bill, BillLine, Case, Label
from invoice_audit.synth.catalogue import SELLERS, make_gstin
from invoice_audit.synth.world import CaseFactory, standard_rate

Inject = Callable[[Case, random.Random, CaseFactory], Label]


def _reprice(line: BillLine, *, quantity: int | None = None, price: int | None = None) -> None:
    line.quantity = quantity if quantity is not None else line.quantity
    line.price = price if price is not None else line.price
    line.value = line.quantity * line.price


def price_above(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    index = rng.randrange(len(case.bill.lines))
    line = case.bill.lines[index]
    extra = max(round(line.price * rng.uniform(0.04, 0.22)) // 5 * 5, line.price // 50 + 5)
    _reprice(line, price=line.price + extra)
    case.bill.settle()
    return Label(Code.PRICE_ABOVE_ORDER, index, extra * line.quantity)


def _extra_quantity(quantity: int, rng: random.Random) -> int:
    return max(1, round(quantity * rng.uniform(0.08, 0.3)))


def quantity_above_order(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    """More than ordered was billed and the stores accepted all of it."""
    index = rng.randrange(len(case.bill.lines))
    line = case.bill.lines[index]
    extra = _extra_quantity(line.quantity, rng)
    _reprice(line, quantity=line.quantity + extra)
    case.records.receipts[-1].lines[index].quantity_accepted += extra
    case.bill.settle()
    return Label(Code.QUANTITY_ABOVE_ORDER, index, extra * line.price)


def quantity_above_receipt(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    """The billed quantity was ordered, but the stores accepted less."""
    index = rng.randrange(len(case.bill.lines))
    line = case.bill.lines[index]
    short = min(_extra_quantity(line.quantity, rng), line.quantity)
    case.records.receipts[-1].lines[index].quantity_accepted -= short
    return Label(Code.QUANTITY_ABOVE_RECEIPT, index, short * line.price)


def tax_type_wrong(case: Case, _rng: random.Random, _: CaseFactory) -> Label:
    case.bill.inter_state = not case.bill.inter_state
    case.bill.settle()
    return Label(Code.TAX_TYPE_WRONG, None, case.bill.tax)


def tax_rate_wrong(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    """Often the rate from before 22 September 2025, as in real invoices of late 2025."""
    index = rng.randrange(len(case.bill.lines))
    line = case.bill.lines[index]
    table = load_rates()
    right = table.lookup(line.item.hsn, case.bill.day)
    assert right is not None  # noqa: S101 - every catalogue item is in the table
    allowed = {item.rate for item in right.rates}
    other_day = date(2025, 6, 1) if right.valid_to is None else date(2025, 12, 1)
    other_period = table.lookup(line.item.hsn, other_day)
    candidates = [item.rate for item in other_period.rates] if other_period else []
    wrong = next((rate for rate in candidates if rate not in allowed), None)
    if wrong is None:
        wrong = rng.choice([rate for rate in map(Decimal, (28, 28, 12)) if rate not in allowed])
    line.rate = wrong
    case.bill.settle()
    excess = max(wrong - max(allowed), Decimal(0))
    return Label(Code.TAX_RATE_WRONG, index, int(line.value * excess / 100 + Decimal("0.5")))


def tax_amount_wrong(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    bill = case.bill
    extra = max(200_00, round(bill.tax * rng.uniform(0.05, 0.2)) // 100 * 100)
    if bill.inter_state:
        bill.igst += extra
    else:
        extra = extra // 200 * 200
        bill.cgst += extra // 2
        bill.sgst += extra // 2
    bill.total += extra
    return Label(Code.TAX_AMOUNT_WRONG, None, extra)


def line_math(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    index = rng.randrange(len(case.bill.lines))
    line = case.bill.lines[index]
    extra = max(150_00, round(line.value * rng.uniform(0.03, 0.15)) // 100 * 100)
    line.value += extra
    case.bill.settle()
    return Label(Code.LINE_MATH, index, extra)


def total_math(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    extra = max(100_00, round(case.bill.total * rng.uniform(0.01, 0.1)) // 1000 * 1000)
    case.bill.total += extra
    return Label(Code.TOTAL_MATH, None, extra)


def duplicate_exact(case: Case, _rng: random.Random, factory: CaseFactory) -> Label:
    """The same invoice arrives again as a new file."""
    factory.register_copy(case, case.bill)
    return Label(Code.DUPLICATE_EXACT, None, case.bill.total)


def _later_day(bill: Bill, days: int) -> date:
    """Move the date, unless a tax rate changes in between: that would be a second error."""
    later = bill.day + timedelta(days=days)
    same = all(standard_rate(line.item, later) == line.rate for line in bill.lines)
    return later if same else bill.day


def duplicate_likely(case: Case, rng: random.Random, factory: CaseFactory) -> Label:
    """The same goods are billed again under a number that is a little different."""
    original = case.bill
    factory.register_copy(case, original)
    number = original.number
    if (rng.random() < 0.5 and len(number) <= 14) or not number[-1].isdigit():
        case.bill = replace(original, number=number + rng.choice(["A", "R", "-R"]))
    else:
        taken = {past.invoice_number for past in case.records.past_invoices}
        others = [number[:-1] + digit for digit in "0123456789"]
        case.bill = replace(
            original,
            number=rng.choice([other for other in others if other not in taken]),
            day=_later_day(original, rng.randint(1, 3)),
        )
    return Label(Code.DUPLICATE_LIKELY, None, case.bill.total)


def supplier_gstin_invalid(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    gstin = case.bill.seller_gstin
    position = rng.randrange(7, 11)
    digit = str((int(gstin[position]) + rng.randint(1, 9)) % 10)
    case.bill.seller_gstin = gstin[:position] + digit + gstin[position + 1 :]
    if check_character(case.bill.seller_gstin[:14]) == gstin[14]:
        raise ValueError("the change must break the check character")
    return Label(Code.SUPPLIER_GSTIN_INVALID, None, case.bill.tax)


def buyer_gstin_wrong(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    case.bill.buyer_gstin = make_gstin(case.bill.buyer.state, "C", "K", rng.randint(1, 999), "Q")
    return Label(Code.BUYER_GSTIN_WRONG, None, case.bill.tax)


def order_not_found(case: Case, _rng: random.Random, _: CaseFactory) -> Label:
    case.bill.po_number = case.bill.po_number[:-4] + f"9{case.bill.po_number[-3:]}"
    return Label(Code.ORDER_NOT_FOUND, None, case.bill.total)


def item_not_ordered(case: Case, rng: random.Random, _: CaseFactory) -> Label:
    others = [seller for seller in SELLERS if seller.party.gstin != case.bill.seller.gstin]
    item = rng.choice(rng.choice(others).items)
    line = BillLine(
        item=item,
        quantity=rng.choice(item.quantities),
        price=rng.randint(item.low, item.high) * 100,
        rate=standard_rate(item, case.bill.day),
    )
    case.bill.lines.append(line)
    case.bill.settle()
    return Label(Code.ITEM_NOT_ORDERED, len(case.bill.lines) - 1, line.value)


INJECTORS: dict[Code, Inject] = {
    Code.DUPLICATE_EXACT: duplicate_exact,
    Code.DUPLICATE_LIKELY: duplicate_likely,
    Code.PRICE_ABOVE_ORDER: price_above,
    Code.QUANTITY_ABOVE_ORDER: quantity_above_order,
    Code.QUANTITY_ABOVE_RECEIPT: quantity_above_receipt,
    Code.ITEM_NOT_ORDERED: item_not_ordered,
    Code.ORDER_NOT_FOUND: order_not_found,
    Code.TAX_TYPE_WRONG: tax_type_wrong,
    Code.TAX_RATE_WRONG: tax_rate_wrong,
    Code.TAX_AMOUNT_WRONG: tax_amount_wrong,
    Code.LINE_MATH: line_math,
    Code.TOTAL_MATH: total_math,
    Code.SUPPLIER_GSTIN_INVALID: supplier_gstin_invalid,
    Code.BUYER_GSTIN_WRONG: buyer_gstin_wrong,
}

# Pairs that do not change what the other one is worth.
PAIRS = [
    (Code.QUANTITY_ABOVE_RECEIPT, Code.TOTAL_MATH),
    (Code.PRICE_ABOVE_ORDER, Code.TOTAL_MATH),
    (Code.QUANTITY_ABOVE_RECEIPT, Code.TAX_TYPE_WRONG),
    (Code.PRICE_ABOVE_ORDER, Code.BUYER_GSTIN_WRONG),
]


def inject(case: Case, codes: tuple[Code, ...], rng: random.Random, factory: CaseFactory) -> Case:
    for code in codes:
        case.labels.append(INJECTORS[code](case, rng, factory))
    case.at_risk = min(sum(label.amount for label in case.labels), case.bill.total)
    return case
