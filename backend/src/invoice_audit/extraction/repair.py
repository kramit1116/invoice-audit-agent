"""Undo one specific scanning error: a rupee sign read as a digit.

Tesseract's English model has no '₹', so '₹4,950.00' often comes out as '24,950.00' or '74,950.00'.
The printed arithmetic shows when that happened. A first digit is dropped only if the numbers do not
agree as read, and agree exactly without it. The note stays on the field for the reviewer.
"""

import re
from collections.abc import Callable
from decimal import Decimal
from itertools import product

from invoice_audit.domain.invoice import Extraction, FieldInfo, FieldStatus, InvoiceLine
from invoice_audit.extraction.normalise import parse_paise, parse_unit_price
from invoice_audit.money import multiply

_LOOKS_LIKE_A_RUPEE_SIGN = re.compile(r"^\s*[2378](?=\d)")


def _without_sign(raw: str | None) -> str | None:
    if raw is None or not _LOOKS_LIKE_A_RUPEE_SIGN.match(raw):
        return None
    return _LOOKS_LIKE_A_RUPEE_SIGN.sub("", raw)


def _options[T](
    info: FieldInfo, value: T | None, parse: Callable[[str], T | None]
) -> list[tuple[T, bool]]:
    """The value as read and, when possible, the value without its first digit."""
    options = [] if value is None else [(value, False)]
    shorter = _without_sign(info.raw)
    if shorter is not None and (parsed := parse(shorter)) is not None:
        options.append((parsed, True))
    return options


def _mark(info: FieldInfo) -> None:
    info.status = FieldStatus.OK
    info.note = f"Read as {info.raw}; the first digit is taken to be the rupee sign."


def repair_rupee_signs(extraction: Extraction) -> None:
    for index, line in enumerate(extraction.invoice.lines):
        _repair_line(extraction.fields, f"lines.{index}", line)
    _repair_totals(extraction)


def _repair_line(fields: dict[str, FieldInfo], path: str, line: InvoiceLine) -> None:
    price_info, value_info = fields[f"{path}.unit_price"], fields[f"{path}.taxable_value"]
    if line.quantity is None:
        return
    prices = _options(price_info, line.unit_price_paise, parse_unit_price)
    values = _options(value_info, line.taxable_value, parse_paise)
    agreeing = [
        (price, value)
        for price, value in product(prices, values)
        if multiply(Decimal(line.quantity), price[0]) == value[0]
    ]
    if len(agreeing) != 1:
        return
    (price, price_changed), (value, value_changed) = agreeing[0]
    line.unit_price_paise, line.taxable_value = price, value
    if price_changed:
        _mark(price_info)
    if value_changed:
        _mark(value_info)


def _repair_totals(extraction: Extraction) -> None:
    invoice = extraction.invoice
    values = [line.taxable_value for line in invoice.lines]
    if not values or any(value is None for value in values):
        return
    line_sum = sum(value for value in values if value is not None)
    _choose(extraction, "taxable_total", line_sum)
    tax = invoice.tax_total
    if tax is not None:
        _choose(extraction, "grand_total", line_sum + tax + (invoice.round_off or 0))


def _choose(extraction: Extraction, name: str, expected: int) -> None:
    info, current = extraction.fields[name], getattr(extraction.invoice, name)
    if current == expected:
        return
    for value, changed in _options(info, current, parse_paise):
        if changed and value == expected:
            setattr(extraction.invoice, name, value)
            _mark(info)
