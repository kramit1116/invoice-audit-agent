"""Turn a reader's raw strings into a typed, grounded Extraction."""

from collections.abc import Callable, Sequence
from typing import Any

from invoice_audit.documents.layout import Line
from invoice_audit.domain.invoice import (
    Extraction,
    FieldInfo,
    FieldStatus,
    Invoice,
    InvoiceLine,
    RawInvoice,
    RawLine,
)
from invoice_audit.extraction import normalise
from invoice_audit.extraction.grounding import Grounder
from invoice_audit.extraction.repair import repair_scanned_amounts

Parser = Callable[[str], Any]

_PARSERS: dict[str, tuple[str, Parser]] = {
    # field: (name in the typed model, parser)
    "supplier_name": ("supplier_name", normalise.parse_text),
    "buyer_name": ("buyer_name", normalise.parse_text),
    "invoice_number": ("invoice_number", normalise.parse_reference),
    "invoice_date": ("invoice_date", normalise.parse_date),
    "po_number": ("po_number", normalise.parse_reference),
    "place_of_supply": ("place_of_supply", normalise.parse_place),
    "description": ("description", normalise.parse_text),
    "hsn": ("hsn", normalise.parse_hsn),
    "quantity": ("quantity", normalise.parse_number),
    "unit": ("unit", normalise.parse_text),
    "unit_price": ("unit_price_paise", normalise.parse_unit_price),
    "taxable_value": ("taxable_value", normalise.parse_paise),
    "gst_rate": ("gst_rate", normalise.parse_rate),
    "cgst_rate": ("cgst_rate", normalise.parse_rate),
    "sgst_rate": ("sgst_rate", normalise.parse_rate),
    "igst_rate": ("igst_rate", normalise.parse_rate),
    "taxable_total": ("taxable_total", normalise.parse_paise),
    "cgst_amount": ("cgst_amount", normalise.parse_paise),
    "sgst_amount": ("sgst_amount", normalise.parse_paise),
    "igst_amount": ("igst_amount", normalise.parse_paise),
    "round_off": ("round_off", normalise.parse_paise),
    "grand_total": ("grand_total", normalise.parse_paise),
}
_NUMERIC = {
    name for name in _PARSERS if name.endswith(("_rate", "_amount", "_total", "_value"))
} | {
    "quantity",
    "unit_price",
    "round_off",
}
# Order matters inside a row: the widest text first, then numbers from the right.
_LINE_ORDER = ("description", "hsn", "taxable_value", "gst_rate", "unit_price", "quantity", "unit")


def parse_field(name: str, text: str, *, scanned: bool = False) -> Any:
    if name.endswith("_gstin"):
        return normalise.parse_gstin(text, scanned=scanned)
    return _PARSERS[name][1](text)


def typed_name(name: str) -> str:
    return _PARSERS[name][0] if name in _PARSERS else name


def build_extraction(raw: RawInvoice, lines: Sequence[Line], reader: str) -> Extraction:
    scanned = any(word.confidence is not None for line in lines for word in line.words)
    grounder = Grounder(lines)
    fields: dict[str, FieldInfo] = {}

    def settle(path: str, name: str, text: str | None, near: int | None) -> tuple[Any, int | None]:
        """Ground and parse one string. Returns the typed value and the line it was found on."""
        if text is None or not text.strip():
            fields[path] = FieldInfo(status=FieldStatus.MISSING)
            return None, None
        value = parse_field(name, text, scanned=scanned)
        match = grounder.find(text, near=near, numeric=name in _NUMERIC, claim=value is not None)
        if match is None and name != "unit":  # a unit may be joined to its number, as in 40Nos
            # The text is not on the page, so its value is not used.
            fields[path] = FieldInfo(raw=text, status=FieldStatus.UNSUPPORTED)
            return None, None
        status = FieldStatus.UNREADABLE if value is None else FieldStatus.OK
        fields[path] = FieldInfo(
            raw=text,
            status=status,
            source=match.source if match else None,
            confidence=match.confidence if match else None,
            note=_gstin_note(name, text, value),
        )
        return value, match.line if match else None

    typed_lines = []
    for index, raw_line in enumerate(raw.lines):
        typed_lines.append(_settle_line(index, raw_line, settle))
    values: dict[str, Any] = {}
    names = [name for name in RawInvoice.model_fields if name != "lines"]
    for name in sorted(names, key=lambda name: name.endswith("_rate")):  # amounts before rates
        values[typed_name(name)], _ = settle(name, name, getattr(raw, name), None)
    extraction = Extraction(
        invoice=Invoice(**values, lines=typed_lines), fields=fields, reader=reader
    )
    if scanned:
        repair_scanned_amounts(extraction)
    return extraction


def _gstin_note(name: str, text: str, value: Any) -> str | None:
    if not name.endswith("_gstin") or value is None or value in text.upper().replace(" ", ""):
        return None
    return f"Scanned as {text}; look-alike characters were turned back."


def _settle_line(
    index: int,
    raw: RawLine,
    settle: Callable[[str, str, str | None, int | None], tuple[Any, int | None]],
) -> InvoiceLine:
    values: dict[str, Any] = {}
    row: int | None = None
    for name in _LINE_ORDER:
        values[typed_name(name)], found = settle(
            f"lines.{index}.{name}", name, getattr(raw, name), row
        )
        if row is None:
            row = found
    return InvoiceLine(**values)
