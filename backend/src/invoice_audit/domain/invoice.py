"""The typed invoice, the raw strings it came from, and where each one is on the page."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from invoice_audit.domain.base import Model


class RawLine(BaseModel):
    """One table row, exactly as printed."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    hsn: str | None = None
    quantity: str | None = None
    unit: str | None = None
    unit_price: str | None = None
    taxable_value: str | None = None
    gst_rate: str | None = None


class RawInvoice(BaseModel):
    """What a reader (model or rules) returns: text copied from the page, nothing computed."""

    model_config = ConfigDict(extra="forbid")

    supplier_name: str | None = None
    supplier_gstin: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    po_number: str | None = None
    place_of_supply: str | None = None
    lines: list[RawLine] = Field(default_factory=list)
    taxable_total: str | None = None
    cgst_rate: str | None = None
    cgst_amount: str | None = None
    sgst_rate: str | None = None
    sgst_amount: str | None = None
    igst_rate: str | None = None
    igst_amount: str | None = None
    round_off: str | None = None
    grand_total: str | None = None

    def items(self) -> Iterator[tuple[str, str | None]]:
        """Every leaf as (path, text), for example ('lines.0.quantity', '10')."""
        for name in type(self).model_fields:
            if name == "lines":
                for index, line in enumerate(self.lines):
                    for part in RawLine.model_fields:
                        yield f"lines.{index}.{part}", getattr(line, part)
            else:
                yield name, getattr(self, name)


class InvoiceLine(Model):
    description: str | None = None
    hsn: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price_paise: Decimal | None = None
    taxable_value: int | None = None
    gst_rate: Decimal | None = None


class Invoice(Model):
    """Typed values. All amounts are integer paise."""

    supplier_name: str | None = None
    supplier_gstin: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    po_number: str | None = None
    place_of_supply: str | None = None
    lines: list[InvoiceLine] = Field(default_factory=list)
    taxable_total: int | None = None
    cgst_rate: Decimal | None = None
    cgst_amount: int | None = None
    sgst_rate: Decimal | None = None
    sgst_amount: int | None = None
    igst_rate: Decimal | None = None
    igst_amount: int | None = None
    round_off: int | None = None
    grand_total: int | None = None

    def get(self, path: str) -> Any:
        target: Any = self
        for part in path.split("."):
            target = target[int(part)] if isinstance(target, list) else getattr(target, part)
        return target

    @property
    def tax_total(self) -> int | None:
        parts = [self.cgst_amount, self.sgst_amount, self.igst_amount]
        known = [part for part in parts if part is not None]
        return sum(known) if known else None


class FieldStatus(StrEnum):
    OK = "ok"  # printed on the page and understood
    MISSING = "missing"  # the reader found nothing
    UNSUPPORTED = "unsupported"  # the reader gave text that is not on the page
    UNREADABLE = "unreadable"  # on the page, but not a valid date, number, ...
    CORRECTED = "corrected"  # typed by a reviewer


class Source(Model):
    """Where a value is printed. Box coordinates are fractions of the page."""

    page: int
    box: tuple[float, float, float, float]
    text: str


class FieldInfo(Model):
    raw: str | None = None
    status: FieldStatus
    source: Source | None = None
    confidence: float | None = None  # lowest OCR confidence of the words, 0 to 1
    note: str | None = None


class Extraction(Model):
    """The result of reading one document."""

    invoice: Invoice
    fields: dict[str, FieldInfo]
    reader: str
    repaired: bool = False
    notes: list[str] = Field(default_factory=list)
