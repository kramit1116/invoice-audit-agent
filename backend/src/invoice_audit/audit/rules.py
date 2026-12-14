"""The audit rules. Each one is a pure function of AuditContext and names what it reads."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from invoice_audit.audit.context import AuditContext
from invoice_audit.audit.duplicates import find_duplicates
from invoice_audit.audit.instructions import find_instruction_lines
from invoice_audit.domain.findings import Code, Finding, RecordRef, Severity
from invoice_audit.domain.invoice import FieldStatus
from invoice_audit.domain.records import OrderLine
from invoice_audit.gst.gstin import check_gstin, state_code
from invoice_audit.gst.states import STATES
from invoice_audit.money import format_inr, multiply, percent_of

Check = Callable[[AuditContext], Iterable[Finding]]

ROUND_OFF_LIMIT_PAISE = 50  # rounding to the nearest rupee moves a total by at most this
WHOLE = "whole"  # overlap key of findings that put the full invoice at risk
TAX = "tax"

REQUIRED_IN_LINE = ("quantity", "unit_price", "taxable_value")


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    reads: frozenset[str]
    check: Check


RULES: list[Rule] = []

# Parts of the records, named like fields so that a rule can declare that it reads them.
ORDER, RECEIPTS, PAST, SUPPLIERS = "@order", "@receipts", "@past", "@suppliers"
MATCHES = {ORDER, "lines.description", "lines.hsn"}
DUPLICATES = {PAST, "invoice_number", "invoice_date", "grand_total", "po_number"}
RATES = {"lines.gst_rate", "cgst_rate", "sgst_rate", "igst_rate"}
TAXES = {"cgst_amount", "sgst_amount", "igst_amount"}


def rule(*reads: str | set[str]) -> Callable[[Check], Check]:
    def register(check: Check) -> Check:
        names = [{item} if isinstance(item, str) else item for item in reads]
        RULES.append(Rule(check.__name__, frozenset(set().union(*names)), check))
        return check

    return register


def _order_ref(ctx: AuditContext, line: OrderLine | None = None) -> list[RecordRef]:
    order = ctx.records.order
    if order is None:
        return []
    label = f"Order {order.number}" + (f", line {line.line_no}" if line else "")
    return [RecordRef(kind="order", id=order.number, label=label)]


def _number(value: Decimal) -> str:
    return f"{value.normalize():f}"


# --- identity -------------------------------------------------------------------------------


@rule("supplier_gstin", TAXES)
def supplier_gstin_is_valid(ctx: AuditContext) -> Iterable[Finding]:
    gstin = ctx.invoice.supplier_gstin
    if gstin is None:
        return
    result = check_gstin(gstin)
    if not result.ok:
        yield Finding(
            code=Code.SUPPLIER_GSTIN_INVALID,
            severity=Severity.HIGH,
            title="Supplier GSTIN is not valid",
            detail=f"{gstin} {result.problem}. Input tax credit cannot be claimed against it.",
            amount_at_risk=ctx.invoice.tax_total or 0,
            fields=["supplier_gstin"],
            facts={"gstin": gstin, "problem": result.problem or ""},
            overlap=TAX,
        )


@rule("supplier_gstin", "supplier_name", SUPPLIERS)
def supplier_is_on_file(ctx: AuditContext) -> Iterable[Finding]:
    gstin = ctx.invoice.supplier_gstin
    if gstin is None or ctx.supplier is not None or not check_gstin(gstin).ok:
        return
    if ctx.supplier_gstin_is_ours:  # reported as a reading problem instead
        return
    yield Finding(
        code=Code.SUPPLIER_UNKNOWN,
        severity=Severity.MEDIUM,
        title="Supplier is not on file",
        detail=f"No supplier record has the GSTIN {gstin}. Confirm who this is before paying.",
        fields=["supplier_gstin"],
        facts={"gstin": gstin, "name": ctx.invoice.supplier_name or ""},
    )


@rule("buyer_gstin", TAXES)
def buyer_gstin_is_ours(ctx: AuditContext) -> Iterable[Finding]:
    gstin = ctx.invoice.buyer_gstin
    if gstin is None or gstin in ctx.records.company_gstins:
        return
    yield Finding(
        code=Code.BUYER_GSTIN_WRONG,
        severity=Severity.HIGH,
        title="Billed to a GSTIN that is not ours",
        detail=(
            f"The invoice is billed to {gstin}. Our registrations are "
            f"{', '.join(sorted(ctx.records.company_gstins))}. "
            "Input tax credit needs the correct one."
        ),
        amount_at_risk=ctx.invoice.tax_total or 0,
        fields=["buyer_gstin"],
        facts={"gstin": gstin},
        overlap=TAX,
    )


@rule("invoice_number")
def invoice_number_follows_rule_46(ctx: AuditContext) -> Iterable[Finding]:
    number = ctx.invoice.invoice_number
    if number is None or len(number) <= 16:
        return
    yield Finding(
        code=Code.NUMBER_FORMAT,
        severity=Severity.LOW,
        title="Invoice number is longer than 16 characters",
        detail=f"{number} has {len(number)} characters. Rule 46(b) of the CGST Rules allows 16.",
        fields=["invoice_number"],
        facts={"number": number},
    )


# --- tax ------------------------------------------------------------------------------------


@rule("supplier_gstin", "buyer_gstin", "place_of_supply", TAXES, ORDER, SUPPLIERS)
def tax_type_matches_place_of_supply(ctx: AuditContext) -> Iterable[Finding]:
    inv = ctx.invoice
    seller = ctx.supplier_state
    place = inv.place_of_supply or (state_code(inv.buyer_gstin) if inv.buyer_gstin else None)
    if seller is None or place is None:
        return
    local_tax = (inv.cgst_amount or 0) + (inv.sgst_amount or 0)
    integrated_tax = inv.igst_amount or 0
    inter_state = seller != place
    wrong = local_tax if inter_state else integrated_tax
    if wrong <= 0:
        return
    kind = "inter" if inter_state else "intra"
    charged, expected = ("CGST and SGST", "IGST") if inter_state else ("IGST", "CGST and SGST")
    yield Finding(
        code=Code.TAX_TYPE_WRONG,
        severity=Severity.HIGH,
        title=f"{charged} charged where {expected} applies",
        detail=(
            f"The supplier is in {STATES[seller]} and the place of supply is {STATES[place]}, so "
            f"this is an {kind}-state supply and {expected} applies. "
            f"The invoice charges {format_inr(wrong)} as {charged}."
        ),
        amount_at_risk=wrong,
        fields=["supplier_gstin", "place_of_supply" if inv.place_of_supply else "buyer_gstin"]
        + (["cgst_amount", "sgst_amount"] if inter_state else ["igst_amount"]),
        facts={
            "supplier_state": seller,
            "place_of_supply": place,
            "charged": charged,
            "expected": expected,
        },
        overlap=TAX,
    )


@rule("invoice_date", "lines.hsn", "lines.taxable_value", RATES)
def tax_rate_is_valid_on_invoice_date(ctx: AuditContext) -> Iterable[Finding]:
    inv = ctx.invoice
    if inv.invoice_date is None:
        return
    for index, line in enumerate(inv.lines):
        charged = ctx.line_rate(index)
        if line.hsn is None or charged is None:
            continue
        rate_field = (
            f"lines.{index}.gst_rate"
            if line.gst_rate is not None
            else ("igst_rate" if inv.igst_rate is not None else "cgst_rate")
        )
        fields = [f"lines.{index}.hsn", rate_field, "invoice_date"]
        period = ctx.rates.lookup(line.hsn, inv.invoice_date)
        if period is None:
            yield Finding(
                code=Code.TAX_RATE_UNCHECKED,
                severity=Severity.LOW,
                title=f"GST rate on line {index + 1} could not be checked",
                detail=(
                    f"The rate table has no entry for HSN {line.hsn} on "
                    f"{inv.invoice_date:%d %b %Y}."
                ),
                fields=fields,
                facts={"hsn": line.hsn},
            )
            continue
        allowed = [item.rate for item in period.rates]
        if charged in allowed:
            continue
        excess = max(charged - max(allowed), Decimal(0))
        yield Finding(
            code=Code.TAX_RATE_WRONG,
            severity=Severity.HIGH if excess else Severity.MEDIUM,
            title=f"GST rate on line {index + 1} is {_number(charged)}%, expected "
            + " or ".join(f"{_number(rate)}%" for rate in allowed),
            detail=(
                f"HSN {line.hsn} ({period.description.lower()}) was taxed at "
                f"{' or '.join(f'{_number(rate)}%' for rate in allowed)} on "
                f"{inv.invoice_date:%d %b %Y}. Source: {period.source}."
            ),
            amount_at_risk=percent_of(line.taxable_value or 0, excess),
            fields=fields,
            records=[
                RecordRef(kind="rate", id=period.heading, label=f"Rate table, HSN {period.heading}")
            ],
            facts={
                "hsn": line.hsn,
                "charged_percent": _number(charged),
                "allowed_percent": ", ".join(_number(rate) for rate in allowed),
            },
            overlap=f"{TAX}.rate.{index}",
        )


@rule("lines.taxable_value", "taxable_total", RATES, TAXES)
def tax_amount_follows_from_rate(ctx: AuditContext) -> Iterable[Finding]:
    inv = ctx.invoice
    if inv.tax_total is None or not inv.lines:
        return
    expected = 0
    for index, line in enumerate(inv.lines):
        rate = ctx.line_rate(index)
        if rate is None or line.taxable_value is None:
            return
        expected += percent_of(line.taxable_value, rate)
    difference = inv.tax_total - expected
    if abs(difference) <= ctx.tolerances.amount_paise:
        return
    fields = [name for name in ("cgst_amount", "sgst_amount", "igst_amount") if inv.get(name)]
    yield Finding(
        code=Code.TAX_AMOUNT_WRONG,
        severity=Severity.HIGH if difference > 0 else Severity.MEDIUM,
        title=f"Tax is {format_inr(abs(difference))} {'more' if difference > 0 else 'less'} "
        "than the printed rates give",
        detail=(
            f"The line values and rates give {format_inr(expected)} of tax. "
            f"The invoice charges {format_inr(inv.tax_total)}."
        ),
        amount_at_risk=max(difference, 0),
        fields=fields,
        facts={"expected": format_inr(expected), "charged": format_inr(inv.tax_total)},
        overlap=f"{TAX}.amount",
    )


# --- arithmetic -----------------------------------------------------------------------------


@rule("lines.quantity", "lines.unit_price", "lines.taxable_value")
def line_value_is_quantity_times_price(ctx: AuditContext) -> Iterable[Finding]:
    for index, line in enumerate(ctx.invoice.lines):
        if line.quantity is None or line.unit_price_paise is None or line.taxable_value is None:
            continue
        expected = multiply(line.quantity, line.unit_price_paise)
        difference = line.taxable_value - expected
        if abs(difference) <= ctx.tolerances.amount_paise:
            continue
        price = format_inr(int(line.unit_price_paise))
        yield Finding(
            code=Code.LINE_MATH,
            severity=Severity.HIGH if difference > 0 else Severity.MEDIUM,
            title=f"Line {index + 1} does not multiply out",
            detail=(
                f"{_number(line.quantity)} × {price} is {format_inr(expected)}, but the line says "
                f"{format_inr(line.taxable_value)}."
            ),
            amount_at_risk=max(difference, 0),
            fields=[
                f"lines.{index}.{part}" for part in ("quantity", "unit_price", "taxable_value")
            ],
            facts={
                "expected": format_inr(expected),
                "printed": format_inr(line.taxable_value),
            },
            overlap=f"line.{index}.math",
        )


@rule("lines.taxable_value", "taxable_total", "round_off", "grand_total", TAXES)
def totals_add_up(ctx: AuditContext) -> Iterable[Finding]:
    inv = ctx.invoice
    tolerance = ctx.tolerances.amount_paise
    values = [line.taxable_value for line in inv.lines]
    line_sum = sum(v for v in values if v is not None) if values and None not in values else None

    if (
        line_sum is not None
        and inv.taxable_total is not None
        and abs(inv.taxable_total - line_sum) > tolerance
    ):
        difference = inv.taxable_total - line_sum
        yield Finding(
            code=Code.TOTAL_MATH,
            severity=Severity.HIGH if difference > 0 else Severity.MEDIUM,
            title="Taxable total does not match the lines",
            detail=(
                f"The lines add up to {format_inr(line_sum)}, but the taxable total says "
                f"{format_inr(inv.taxable_total)}."
            ),
            amount_at_risk=max(difference, 0),
            fields=["taxable_total"],
            facts={"expected": format_inr(line_sum), "printed": format_inr(inv.taxable_total)},
            overlap="total.taxable",
        )

    base = inv.taxable_total if inv.taxable_total is not None else line_sum
    if base is None or inv.grand_total is None or inv.tax_total is None:
        return
    round_off = inv.round_off or 0
    if abs(round_off) > ROUND_OFF_LIMIT_PAISE:
        yield Finding(
            code=Code.TOTAL_MATH,
            severity=Severity.HIGH if round_off > 0 else Severity.MEDIUM,
            title=f"Round-off of {format_inr(round_off)} is more than 50 paise",
            detail="Rounding to the nearest rupee can change a total by at most 50 paise.",
            amount_at_risk=max(round_off, 0),
            fields=["round_off"],
            facts={"round_off": format_inr(round_off)},
            overlap="total.round_off",
        )
    expected = base + inv.tax_total + round_off
    difference = inv.grand_total - expected
    if abs(difference) > tolerance:
        yield Finding(
            code=Code.TOTAL_MATH,
            severity=Severity.HIGH if difference > 0 else Severity.MEDIUM,
            title=f"Invoice total is {format_inr(abs(difference))} "
            f"{'too high' if difference > 0 else 'too low'}",
            detail=(
                f"Taxable value {format_inr(base)} plus tax {format_inr(inv.tax_total)}"
                + (f" and round-off {format_inr(round_off)}" if round_off else "")
                + f" is {format_inr(expected)}. The invoice asks for {format_inr(inv.grand_total)}."
            ),
            amount_at_risk=max(difference, 0),
            fields=["grand_total"],
            facts={"expected": format_inr(expected), "printed": format_inr(inv.grand_total)},
            overlap="total.grand",
        )


# --- duplicates -----------------------------------------------------------------------------


@rule(DUPLICATES)
def not_billed_before(ctx: AuditContext) -> Iterable[Finding]:
    for duplicate in find_duplicates(ctx)[:1]:
        past = duplicate.past
        when = f" dated {past.invoice_date:%d %b %Y}" if past.invoice_date else ""
        yield Finding(
            code=Code.DUPLICATE_EXACT if duplicate.exact else Code.DUPLICATE_LIKELY,
            severity=Severity.HIGH,
            title=(
                f"Already billed as {past.invoice_number}"
                if duplicate.exact
                else f"Looks like a repeat of {past.invoice_number}"
            ),
            detail=(
                f"Invoice {past.invoice_number}{when} is already in the register: "
                f"{'; '.join(duplicate.reasons)}."
            ),
            amount_at_risk=ctx.invoice.grand_total or 0,
            fields=["invoice_number", "invoice_date", "grand_total"],
            records=[RecordRef(kind="invoice", id=past.id, label=f"Invoice {past.invoice_number}")],
            facts={
                "earlier_number": past.invoice_number or "",
                "reasons": "; ".join(duplicate.reasons),
            },
            overlap=WHOLE,
        )


# --- three-way match ------------------------------------------------------------------------


@rule("po_number", "supplier_gstin", "grand_total", ORDER, SUPPLIERS)
def order_exists(ctx: AuditContext) -> Iterable[Finding]:
    inv, order = ctx.invoice, ctx.records.order
    if inv.po_number is None:
        yield Finding(
            code=Code.ORDER_NOT_FOUND,
            severity=Severity.MEDIUM,
            title="No purchase order number on the invoice",
            detail="Quantity and price cannot be checked without an order.",
            fields=["po_number"],
        )
        return
    records: list[RecordRef] = []
    if order is None:
        title = f"Purchase order {inv.po_number} does not exist"
        detail = "Nothing on record shows that this purchase was authorised."
    elif ctx.supplier is not None and order.supplier_gstin != ctx.supplier.gstin:
        title = f"Purchase order {inv.po_number} belongs to another supplier"
        detail = (
            f"The order was placed with {order.supplier_gstin}. "
            f"This invoice is from {ctx.supplier.gstin}."
        )
        records = _order_ref(ctx)
    else:
        return
    yield Finding(
        code=Code.ORDER_NOT_FOUND,
        severity=Severity.HIGH,
        title=title,
        detail=detail,
        amount_at_risk=inv.grand_total or 0,
        fields=["po_number"],
        records=records,
        facts={"order": inv.po_number},
        overlap=WHOLE,
    )


@rule(MATCHES, "lines.taxable_value")
def items_were_ordered(ctx: AuditContext) -> Iterable[Finding]:
    if ctx.records.order is None:
        return
    for match in ctx.line_matches:
        if match.order_line_no is not None:
            continue
        line = ctx.invoice.lines[match.invoice_index]
        if line.description is None and line.hsn is None:
            continue
        yield Finding(
            code=Code.ITEM_NOT_ORDERED,
            severity=Severity.HIGH,
            title=f"Line {match.invoice_index + 1} is not on the purchase order",
            detail=(
                f"“{line.description or line.hsn}” does not match any line of order "
                f"{ctx.records.order.number}."
            ),
            amount_at_risk=line.taxable_value or 0,
            fields=[f"lines.{match.invoice_index}.description"],
            records=_order_ref(ctx),
            facts={"item": line.description or ""},
            overlap=f"line.{match.invoice_index}.item",
        )


@rule(MATCHES, "lines.unit_price", "lines.quantity")
def price_is_within_order(ctx: AuditContext) -> Iterable[Finding]:
    for match in ctx.line_matches:
        line = ctx.invoice.lines[match.invoice_index]
        if match.order_line_no is None or line.unit_price_paise is None:
            continue
        ordered = ctx.order_line(match.order_line_no)
        limit = ordered.unit_price_paise * (1 + ctx.tolerances.price_percent / 100)
        if line.unit_price_paise <= limit:
            continue
        excess = line.unit_price_paise - ordered.unit_price_paise
        percent = (excess * 100 / ordered.unit_price_paise).quantize(Decimal("0.1"))
        yield Finding(
            code=Code.PRICE_ABOVE_ORDER,
            severity=Severity.HIGH,
            title=f"Line {match.invoice_index + 1} is priced {percent}% above the order",
            detail=(
                f"Ordered at {format_inr(int(ordered.unit_price_paise))} per {ordered.unit}, "
                f"billed at {format_inr(int(line.unit_price_paise))}. Amounts exclude GST."
            ),
            amount_at_risk=multiply(line.quantity or Decimal(0), excess),
            fields=[f"lines.{match.invoice_index}.unit_price"],
            records=_order_ref(ctx, ordered),
            facts={
                "ordered_price": format_inr(int(ordered.unit_price_paise)),
                "billed_price": format_inr(int(line.unit_price_paise)),
                "percent": str(percent),
            },
            overlap=f"line.{match.invoice_index}.price",
        )


def _billed_before(ctx: AuditContext, order_line_no: int) -> Decimal:
    """Quantity billed earlier on this order line, leaving out invoices this one repeats.

    Without that exception every duplicate would also be reported as over-delivery.
    """
    repeats = {duplicate.past.id for duplicate in find_duplicates(ctx)}
    order = ctx.records.order
    return sum(
        (
            past.billed.get(order_line_no, Decimal(0))
            for past in ctx.records.past_invoices
            if order and past.order_number == order.number and past.id not in repeats
        ),
        Decimal(0),
    )


def _quantity_finding(
    ctx: AuditContext, match_index: int, ordered: OrderLine, allowed: Decimal, what: str
) -> tuple[Decimal, dict[str, str]] | None:
    quantity = ctx.invoice.lines[match_index].quantity
    if quantity is None:
        return None
    before = _billed_before(ctx, ordered.line_no)
    total = before + quantity
    if total <= allowed * (1 + ctx.tolerances.quantity_percent / 100):
        return None
    excess = min(quantity, total - allowed)
    return excess, {
        what: _number(allowed),
        "billed_now": _number(quantity),
        "billed_before": _number(before),
        "excess": _number(excess),
    }


def _billed_text(facts: dict[str, str], unit: str) -> str:
    before = facts["billed_before"]
    earlier = f" and earlier invoices {before}" if before != "0" else ""
    return f"This invoice bills {facts['billed_now']} {unit}{earlier}."


@rule(MATCHES, DUPLICATES, "lines.quantity")
def quantity_is_within_order(ctx: AuditContext) -> Iterable[Finding]:
    for match in ctx.line_matches:
        if match.order_line_no is None:
            continue
        ordered = ctx.order_line(match.order_line_no)
        over = _quantity_finding(ctx, match.invoice_index, ordered, ordered.quantity, "ordered")
        if over is None:
            continue
        excess, facts = over
        yield Finding(
            code=Code.QUANTITY_ABOVE_ORDER,
            severity=Severity.HIGH,
            title=f"Line {match.invoice_index + 1} bills {facts['excess']} {ordered.unit} "
            "more than ordered",
            detail=f"Ordered {facts['ordered']} {ordered.unit}. "
            + _billed_text(facts, ordered.unit),
            amount_at_risk=multiply(excess, ordered.unit_price_paise),
            fields=[f"lines.{match.invoice_index}.quantity"],
            records=_order_ref(ctx, ordered),
            facts=facts,
            overlap=f"line.{match.invoice_index}.quantity",
        )


@rule(MATCHES, DUPLICATES, RECEIPTS, "lines.quantity")
def quantity_was_received(ctx: AuditContext) -> Iterable[Finding]:
    for match in ctx.line_matches:
        if match.order_line_no is None:
            continue
        ordered = ctx.order_line(match.order_line_no)
        accepted = sum(
            (
                line.quantity_accepted
                for receipt in ctx.records.receipts
                for line in receipt.lines
                if line.order_line_no == ordered.line_no
            ),
            Decimal(0),
        )
        over = _quantity_finding(ctx, match.invoice_index, ordered, accepted, "received")
        if over is None:
            continue
        excess, facts = over
        receipts = [
            RecordRef(kind="receipt", id=receipt.number, label=f"Receipt {receipt.number}")
            for receipt in ctx.records.receipts
        ]
        yield Finding(
            code=Code.QUANTITY_ABOVE_RECEIPT,
            severity=Severity.HIGH,
            title=f"Line {match.invoice_index + 1} bills {facts['excess']} {ordered.unit} "
            "that were not received",
            detail=(
                (
                    f"Stores accepted {facts['received']} {ordered.unit}. "
                    if receipts
                    else "There is no goods receipt for this order. "
                )
                + _billed_text(facts, ordered.unit)
            ),
            amount_at_risk=multiply(excess, ordered.unit_price_paise),
            fields=[f"lines.{match.invoice_index}.quantity"],
            records=[*_order_ref(ctx, ordered), *receipts],
            facts=facts,
            overlap=f"line.{match.invoice_index}.quantity",
        )


# --- reading --------------------------------------------------------------------------------

REQUIRED = (
    "supplier_gstin",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "grand_total",
)
_PROBLEM = {
    FieldStatus.MISSING: "was not found on the document",
    FieldStatus.UNSUPPORTED: "was given by the reader but is not printed on the document",
    FieldStatus.UNREADABLE: "could not be understood",
}


@rule("*")
def fields_were_read(ctx: AuditContext) -> Iterable[Finding]:
    """One finding for everything a person should read for themselves."""
    wanted = list(REQUIRED) + [
        f"lines.{index}.{part}"
        for index in range(len(ctx.invoice.lines))
        for part in REQUIRED_IN_LINE
    ]
    doubtful = [
        (path, ctx.extraction.fields[path].status)
        for path in wanted
        if path in ctx.extraction.fields and ctx.extraction.fields[path].status in _PROBLEM
    ]
    # A person can clear a field in a correction. Its status then says "corrected", but the value
    # is still absent and the checks that need it are still skipped.
    already = {path for path, _ in doubtful}
    doubtful.extend(
        (path, FieldStatus.MISSING)
        for path in REQUIRED
        if path not in already and getattr(ctx.invoice, path) is None
    )
    if not ctx.invoice.lines:
        doubtful.append(("lines", FieldStatus.MISSING))
    if ctx.supplier_gstin_is_ours:
        doubtful.append(("supplier_gstin", FieldStatus.UNREADABLE))
    if not doubtful:
        return
    yield Finding(
        code=Code.FIELD_UNCERTAIN,
        severity=Severity.MEDIUM,
        title=f"{len(doubtful)} field{'s' if len(doubtful) > 1 else ''} could not be read",
        detail="Checks that need them were skipped. "
        + " ".join(f"{_label(path)} {_PROBLEM[status]}." for path, status in doubtful[:6]),
        fields=[path for path, _ in doubtful if path != "lines"],
        facts={path: status.value for path, status in doubtful},
    )


def _label(path: str) -> str:
    parts = path.split(".")
    name = parts[-1].replace("_", " ").replace("gstin", "GSTIN")
    if len(parts) == 3:
        return f"Line {int(parts[1]) + 1} {name}"
    return name[0].upper() + name[1:]


@rule("@document")
def text_addressed_to_a_machine(ctx: AuditContext) -> Iterable[Finding]:
    found = find_instruction_lines(ctx.document_lines)
    if found:
        quoted = found[0] if len(found[0]) <= 160 else found[0][:157] + "..."
        yield Finding(
            code=Code.INSTRUCTION_TEXT,
            severity=Severity.MEDIUM,
            title="The document contains text addressed to an automated reader",
            detail=f"It says: “{quoted}”. It had no effect on these checks.",
            facts={"lines": str(len(found))},
        )
