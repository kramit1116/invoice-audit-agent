"""Read an invoice with label patterns and table geometry, without any model.

This is the baseline. It was written against the train and dev layouts only.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from invoice_audit.documents.layout import Cell, Line
from invoice_audit.documents.model import Word
from invoice_audit.domain.invoice import RawInvoice, RawLine
from invoice_audit.extraction import normalise

_GSTIN = re.compile(r"\b[0-9OQ][0-9OILSZB][A-Z0-9]{10,12}[Z2][0-9A-Z]\b")
_MONEY = re.compile(r"(?:₹|rs\.?|inr)?\s*[-(]?\d[\d,]*\.\d{2}\)?", re.IGNORECASE)
_PERCENT = re.compile(r"\d{1,2}(?:\.\d+)?\s*%")

_LABELS: dict[str, re.Pattern[str]] = {
    name: re.compile(rf"^\W*(?:{pattern})\s*[.:#-]*\s*", re.IGNORECASE)
    for name, pattern in {
        "invoice_number": r"(?:tax\s+)?inv(?:oice)?\s*(?:no|number|num|#)",
        "invoice_date": r"(?:inv(?:oice)?\s*)?date[d]?|issued\s+on|date\s+of\s+issue",
        "po_number": r"(?:buyer'?s\s+order|customer\s+po|p\.?o\.?|purchase\s+order|order)"
        r"\s*(?:no|number|reference|ref|#)?",
        "place_of_supply": r"place\s+of\s+supply|supply",
    }.items()
}
_WHOLE_LABELS = {
    "invoice_number": ("invoice no", "invoice number", "inv no", "tax invoice #"),
    "invoice_date": ("invoice date", "dated", "issued on"),
    "po_number": ("po reference", "buyer's order no", "customer po", "po no"),
    "place_of_supply": ("place of supply",),
}
_BUYER = re.compile(
    r"^\W*(?:(?:buyer|customer|consignee)\b\s*(?:\(\s*bill\s*to\))?|bill(?:ed)?\s*to\b|to\s*:)",
    re.IGNORECASE,
)
_NOT_A_NAME = re.compile(r"invoice|original|duplicate|gst|page|seller|customer", re.IGNORECASE)

_COLUMNS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "hsn": r"hsn",
        "description": r"description|item|product|goods",
        "quantity": r"qty|quantity",
        "unit": r"^(unit|uom|per)$",
        "unit_price": r"price|rate$",
        "gst_rate": r"gst|tax\s*%",
        "taxable_value": r"amount|value",
    }.items()
}
_END_OF_TABLE = re.compile(
    r"\b(sub\s*total|total|taxable|before tax|cgst|sgst|igst|round)", re.IGNORECASE
)
_TOTALS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "cgst": r"\bcgst\b",
        "sgst": r"\b(sgst|utgst)\b",
        "igst": r"\bigst\b",
        "round_off": r"\bround",
        "taxable_total": r"sub\s*total|taxable|before\s+tax",
        "grand_total": r"\b(grand\s+)?total\b|net\s+amount",
    }.items()
}


@dataclass(slots=True)
class _Table:
    header: int
    end: int
    columns: dict[str, Cell]
    rows: list[dict[str, list[Word]]] = field(default_factory=list)


def read_with_rules(lines: Sequence[Line]) -> RawInvoice:
    table = _find_table(lines)
    body_end = table.end if table else 0
    head = lines[: table.header] if table else lines
    supplier_gstin, buyer_gstin = _gstins(head)
    supplier, buyer = _names(head)
    totals = _totals(lines[body_end:])
    return RawInvoice(
        supplier_name=supplier,
        supplier_gstin=supplier_gstin,
        buyer_name=buyer,
        buyer_gstin=buyer_gstin,
        invoice_number=_labelled(head, "invoice_number"),
        invoice_date=_labelled(head, "invoice_date"),
        po_number=_labelled(head, "po_number"),
        place_of_supply=_labelled(head, "place_of_supply"),
        lines=_table_lines(table) if table else [],
        **totals,
    )


# --- labels ---------------------------------------------------------------------------------


def _is_label(text: str) -> bool:
    return any(
        (pattern.match(text) and not pattern.sub("", text)) or _is_blurred(name, text)
        for name, pattern in _LABELS.items()
    )


def _is_blurred(name: str, text: str) -> bool:
    """True for a label that a scan changed a little, such as 'Inv0fce number'."""
    plain = text.lower().strip(" .:-")
    return any(fuzz.ratio(plain, label) >= 80 for label in _WHOLE_LABELS.get(name, ()))


def _accepts(name: str, text: str) -> bool:
    if name == "invoice_date":
        return normalise.parse_date(text) is not None
    if name == "place_of_supply":
        return normalise.parse_state(text) is not None
    return normalise.parse_reference(text) is not None


def _labelled(lines: Sequence[Line], name: str) -> str | None:
    """Value after a label: in the same cell, in the next cell, or in the cell below."""
    pattern = _LABELS[name]
    for index, line in enumerate(lines):
        for position, cell in enumerate(line.cells):
            found = pattern.match(cell.text)
            if not found and not _is_blurred(name, cell.text):
                continue
            rest = cell.text[found.end() :].strip() if found else ""
            if rest and _accepts(name, rest):
                return rest
            after = line.cells[position + 1 : position + 2]
            if after and not rest and _accepts(name, after[0].text.lstrip(": ")):
                return after[0].text.lstrip(": ")
            below = _below(lines[index + 1 : index + 3], cell)
            if below and not rest and _accepts(name, below.text):
                return below.text
    return None


def _below(lines: Sequence[Line], cell: Cell) -> Cell | None:
    for line in lines:
        for candidate in line.cells:
            if abs(candidate.x0 - cell.x0) < 0.02 and not _is_label(candidate.text):
                return candidate
    return None


# --- parties --------------------------------------------------------------------------------


def _gstins(lines: Sequence[Line]) -> tuple[str | None, str | None]:
    """The seller's number is printed before the buyer's in every layout seen so far."""
    found = [match.group() for line in lines for match in _GSTIN.finditer(line.text.upper())]
    first, second, *_ = [*found, None, None]
    return first, second


def _names(lines: Sequence[Line]) -> tuple[str | None, str | None]:
    named = [
        (cell.words[0].height, cell.text)
        for line in lines[:8]
        for cell in line.cells[:1]
        if len(cell.text) > 5
        and not _NOT_A_NAME.search(cell.text)
        and not _is_label(cell.text)
        and not any(char.isdigit() for char in cell.text)
    ]
    tallest = max((height for height, _ in named), default=0.0)
    supplier = next((text for height, text in named if height > 0.75 * tallest), None)
    buyer = None
    for index, line in enumerate(lines):
        for cell in line.cells:
            found = _BUYER.search(cell.text)
            if not found or _LABELS["po_number"].match(cell.text):
                continue
            rest = cell.text[found.end() :].strip(" :)")
            below = _below(lines[index + 1 : index + 2], cell)
            buyer = rest if len(rest) > 5 else below.text if below else None
            if buyer:
                return supplier, buyer
    return supplier, buyer


# --- table ----------------------------------------------------------------------------------


def _header_columns(line: Line) -> dict[str, Cell]:
    columns: dict[str, Cell] = {}
    for cell in line.cells:
        for name, pattern in _COLUMNS.items():
            if name not in columns and pattern.search(cell.text):
                columns[name] = cell
                break
    return columns


def _find_table(lines: Sequence[Line]) -> _Table | None:
    for index, line in enumerate(lines):
        columns = _header_columns(line)
        if len(columns) < 4 or "quantity" not in columns:
            continue
        table = _Table(index, index + 1, columns)
        for offset, row in enumerate(lines[index + 1 :], start=index + 1):
            table.end = offset
            if _END_OF_TABLE.search(row.text) and len(row.cells) < 5:
                break
            cells = _assign(row, columns)
            if cells.get("taxable_value") and cells.get("quantity"):
                table.rows.append(cells)
            elif table.rows and (rate := _PERCENT.search(row.text)):
                extra = [word for word in row.words if word.text in rate.group()]
                table.rows[-1].setdefault("gst_rate", extra or row.words[-1:])
            elif table.rows:
                break
        return table
    return None


def _assign(row: Line, columns: dict[str, Cell]) -> dict[str, list[Word]]:
    """Give each cell to the column heading whose left, right or middle it lines up with."""
    assigned: dict[str, list[Word]] = {}
    for cell in row.cells:
        for part in _split_number_and_text(cell):
            name = min(columns, key=lambda key: _distance(part, columns[key]))
            if _distance(part, columns[name]) < 0.12:
                assigned.setdefault(name, []).extend(part.words)
    return assigned


def _split_number_and_text(cell: Cell) -> list[Cell]:
    """A narrow gap can join two columns; split before and after a money amount."""
    parts: list[Cell] = [Cell([cell.words[0]])]
    for word in cell.words[1:]:
        if _MONEY.fullmatch(word.text) or _MONEY.fullmatch(parts[-1].words[-1].text):
            parts.append(Cell([word]))
        else:
            parts[-1].words.append(word)
    return parts


def _distance(cell: Cell, heading: Cell) -> float:
    return min(
        abs(cell.x0 - heading.x0), abs(cell.x1 - heading.x1), abs(cell.centre - heading.centre)
    )


def _table_lines(table: _Table) -> list[RawLine]:
    result = []
    for row in table.rows:
        text = {name: " ".join(word.text for word in words) for name, words in row.items()}
        quantity, unit = _quantity(text.get("quantity", ""))
        rate = _PERCENT.search(text.get("gst_rate", ""))
        result.append(
            RawLine(
                description=re.sub(r"^\d{1,2}\s+", "", text.get("description", "")) or None,
                hsn=text.get("hsn"),
                quantity=quantity,
                unit=text.get("unit") or unit,
                unit_price=_last_money(text.get("unit_price", "")),
                taxable_value=_last_money(text.get("taxable_value", "")),
                gst_rate=rate.group() if rate else None,
            )
        )
    return result


def _quantity(text: str) -> tuple[str | None, str | None]:
    found = re.match(r"\s*(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z]+)?", text)
    return (found.group(1), found.group(2)) if found else (None, None)


def _last_money(text: str) -> str | None:
    amounts = _MONEY.findall(text)
    return amounts[-1].strip() if amounts else None


# --- totals ---------------------------------------------------------------------------------


def _totals(lines: Sequence[Line]) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for line in lines:
        text = line.text
        amount = _last_money(text)
        if amount is None:
            continue
        for name, pattern in _TOTALS.items():
            if not pattern.search(text):
                continue
            key = f"{name}_amount" if name in {"cgst", "sgst", "igst"} else name
            if key not in values:
                values[key] = amount
                rate = _PERCENT.search(text)
                if key.endswith("_amount") and rate:
                    values[f"{name}_rate"] = rate.group()
            break
    return values
