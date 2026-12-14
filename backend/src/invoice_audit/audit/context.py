"""Everything a rule may look at. Rules are pure functions of this object."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import cached_property

from invoice_audit.audit.lines import LineMatch, match_lines
from invoice_audit.domain.invoice import Extraction, Invoice
from invoice_audit.domain.records import OrderLine, Records, Supplier
from invoice_audit.gst.gstin import state_code
from invoice_audit.gst.rates import RateTable, load_rates


@dataclass(frozen=True, slots=True)
class Tolerances:
    """How far apart two numbers may be before it is worth a person's time."""

    amount_paise: int = 100  # one rupee, see "Rounding" in docs/gst-rules.md
    price_percent: Decimal = Decimal(1)
    quantity_percent: Decimal = Decimal(0)
    duplicate_days: int = 45


@dataclass(frozen=True)
class AuditContext:
    extraction: Extraction
    records: Records
    document_lines: tuple[str, ...] = ()
    tolerances: Tolerances = field(default_factory=Tolerances)
    rates: RateTable = field(default_factory=load_rates)

    @property
    def invoice(self) -> Invoice:
        return self.extraction.invoice

    @cached_property
    def supplier(self) -> Supplier | None:
        """The supplier on file with this GSTIN."""
        gstin = self.invoice.supplier_gstin
        return next((s for s in self.records.suppliers if s.gstin == gstin), None)

    @property
    def supplier_gstin_is_ours(self) -> bool:
        """The reader mixed up the two parties, usually because a scan hid one number."""
        return self.invoice.supplier_gstin in self.records.company_gstins

    @property
    def supplier_state(self) -> str | None:
        """From the printed GSTIN, or from the order when the printed one cannot be used."""
        printed = self.invoice.supplier_gstin
        if printed is not None and not self.supplier_gstin_is_ours:
            return state_code(printed)
        order = self.records.order
        return state_code(order.supplier_gstin) if order else None

    @cached_property
    def line_matches(self) -> tuple[LineMatch, ...]:
        order = self.records.order
        return match_lines(self.invoice.lines, order.lines) if order else ()

    def order_line(self, line_no: int) -> OrderLine:
        if self.records.order is None:
            raise LookupError("no order")
        return next(line for line in self.records.order.lines if line.line_no == line_no)

    def line_rate(self, index: int) -> Decimal | None:
        """GST rate of a line: printed on the line, or taken from the tax summary."""
        inv = self.invoice
        if inv.lines[index].gst_rate is not None:
            return inv.lines[index].gst_rate
        if inv.igst_rate is not None:
            return inv.igst_rate
        if inv.cgst_rate is not None and inv.sgst_rate is not None:
            return inv.cgst_rate + inv.sgst_rate
        return None


def financial_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"
