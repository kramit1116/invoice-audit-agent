"""Undo two scanning errors that change an amount by a factor: a rupee sign read as a digit, and a
lost decimal point.

Tesseract's English model has no '₹', so '₹4,950.00' can come out as '24,950.00'. Small print loses
its points, so '31.75' can come out as '3175'. The printed arithmetic shows when that happened: a
different reading is used only if the numbers do not agree as read and agree exactly with the fewest
changes. The field keeps a note for the reviewer. An amount without a point that cannot be proved is
marked unreadable instead of being trusted.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import product

from invoice_audit.domain.invoice import Extraction, FieldInfo, FieldStatus, Invoice, InvoiceLine
from invoice_audit.extraction.normalise import parse_number
from invoice_audit.money import PAISE, multiply, percent_of, to_paise

_SIGN_AS_DIGIT = re.compile(r"^\s*[2378](?=\d)")
_TWO_DECIMALS = re.compile(r"\d\.\d\d\b")
_SIGN = "the first digit is taken to be the rupee sign"
_POINT = "the decimal point was lost"
_AMOUNTS = ("taxable_total", "cgst_amount", "sgst_amount", "igst_amount", "grand_total")


@dataclass(frozen=True, slots=True)
class _Reading:
    """One way to read the printed text, in rupees."""

    rupees: Decimal
    changes: tuple[str, ...] = ()  # what must have gone wrong; empty means exactly as read

    @property
    def paise(self) -> int:
        return to_paise(self.rupees)


def repair_scanned_amounts(extraction: Extraction) -> None:
    if not _prints_decimals(extraction.fields):
        return
    for index, line in enumerate(extraction.invoice.lines):
        _repair_line(extraction.fields, f"lines.{index}", line)
    _repair_totals(extraction)
    _distrust_pointless_amounts(extraction)


def _prints_decimals(fields: dict[str, FieldInfo]) -> bool:
    return any(
        info.raw and _TWO_DECIMALS.search(info.raw)
        for path, info in fields.items()
        if path.split(".")[-1] in {*_AMOUNTS, "unit_price", "taxable_value"}
    )


def _lost_its_point(info: FieldInfo) -> bool:
    return bool(info.raw) and "." not in (info.raw or "") and info.status is FieldStatus.OK


def _readings(info: FieldInfo) -> list[_Reading]:
    """As read first, then the other ways this text could have come about."""
    if info.raw is None or info.status is FieldStatus.MISSING:
        return []
    texts: list[tuple[str, tuple[str, ...]]] = [(info.raw, ())]
    if _SIGN_AS_DIGIT.match(info.raw):
        texts.append((_SIGN_AS_DIGIT.sub("", info.raw), (_SIGN,)))
    readings = []
    for text, changes in texts:
        value = parse_number(text)
        if value is None:
            continue
        readings.append(_Reading(value, changes))
        if "." not in text:
            readings.append(_Reading(value / 100, (*changes, _POINT)))
    return readings


def _accept(info: FieldInfo, reading: _Reading) -> None:
    info.status = FieldStatus.OK
    if reading.changes:
        info.note = f"Read as {info.raw}; {' and '.join(reading.changes)}. The sums agree this way."


def _repair_line(fields: dict[str, FieldInfo], path: str, line: InvoiceLine) -> None:
    quantity = line.quantity
    if quantity is None:
        return
    price_info, value_info = fields[f"{path}.unit_price"], fields[f"{path}.taxable_value"]
    agreeing = [
        (price, value)
        for price, value in product(_readings(price_info), _readings(value_info))
        if multiply(quantity, price.rupees * PAISE) == value.paise
    ]
    fewest = min((_changes(pair) for pair in agreeing), default=0)
    simplest = [pair for pair in agreeing if _changes(pair) == fewest]
    if len(simplest) != 1:
        return
    if fewest == 0 and _lost_its_point(price_info) and _lost_its_point(value_info):
        return  # both lost it: the sum agrees by itself and proves nothing
    price, value = simplest[0]
    line.unit_price_paise, line.taxable_value = price.rupees * PAISE, value.paise
    _accept(price_info, price)
    _accept(value_info, value)


def _changes(pair: tuple[_Reading, _Reading]) -> int:
    return len(pair[0].changes) + len(pair[1].changes)


def _repair_totals(extraction: Extraction) -> None:
    invoice = extraction.invoice
    values = [line.taxable_value for line in invoice.lines]
    if not values or any(value is None for value in values):
        return
    line_sum = sum(value for value in values if value is not None)
    _choose(extraction, "taxable_total", [line_sum])
    _repair_taxes(extraction)
    if invoice.tax_total is not None:
        _choose(
            extraction, "grand_total", [line_sum + invoice.tax_total + (invoice.round_off or 0)]
        )


def _repair_taxes(extraction: Extraction) -> None:
    invoice = extraction.invoice
    tax = _expected_tax(invoice)
    if tax is None:
        return
    _choose(extraction, "igst_amount", range(tax - 1, tax + 2))
    half = tax // 2
    for name in ("cgst_amount", "sgst_amount"):
        _choose(extraction, name, range(half - 1, half + 3))


def _expected_tax(invoice: Invoice) -> int | None:
    both = (invoice.cgst_rate or Decimal(0)) + (invoice.sgst_rate or Decimal(0))
    summary_rate = invoice.igst_rate or (both or None)
    total = 0
    for line in invoice.lines:
        rate = line.gst_rate if line.gst_rate is not None else summary_rate
        if rate is None or line.taxable_value is None:
            return None
        total += percent_of(line.taxable_value, rate)
    return total


def _choose(extraction: Extraction, name: str, expected: Sequence[int]) -> None:
    info = extraction.fields[name]
    current = getattr(extraction.invoice, name)
    if current is None or current in expected:
        return
    for reading in _readings(info):
        if reading.changes and reading.paise in expected:
            setattr(extraction.invoice, name, reading.paise)
            _accept(info, reading)
            return


def _distrust_pointless_amounts(extraction: Extraction) -> None:
    """Every other amount on this page has two decimals, so this one was not read correctly."""

    def doubt(path: str) -> bool:
        info = extraction.fields[path]
        if not _lost_its_point(info) or info.note:
            return False
        info.status = FieldStatus.UNREADABLE
        info.note = "The decimal point could not be read."
        return True

    for name in _AMOUNTS:
        if doubt(name):
            setattr(extraction.invoice, name, None)
    for index, line in enumerate(extraction.invoice.lines):
        if doubt(f"lines.{index}.unit_price"):
            line.unit_price_paise = None
        if doubt(f"lines.{index}.taxable_value"):
            line.taxable_value = None
