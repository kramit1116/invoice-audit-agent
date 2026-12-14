"""What the audit reports."""

from enum import StrEnum

from pydantic import Field

from invoice_audit.domain.base import Model


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Code(StrEnum):
    SUPPLIER_GSTIN_INVALID = "gstin.supplier_invalid"
    SUPPLIER_UNKNOWN = "gstin.supplier_unknown"
    BUYER_GSTIN_WRONG = "gstin.buyer_wrong"
    TAX_TYPE_WRONG = "tax.type_wrong"
    TAX_RATE_WRONG = "tax.rate_wrong"
    TAX_RATE_UNCHECKED = "tax.rate_unchecked"
    TAX_AMOUNT_WRONG = "tax.amount_wrong"
    LINE_MATH = "math.line"
    TOTAL_MATH = "math.total"
    DUPLICATE_EXACT = "duplicate.exact"
    DUPLICATE_LIKELY = "duplicate.likely"
    ORDER_NOT_FOUND = "order.not_found"
    ITEM_NOT_ORDERED = "order.item_not_ordered"
    PRICE_ABOVE_ORDER = "order.price_above"
    QUANTITY_ABOVE_ORDER = "order.quantity_above"
    QUANTITY_ABOVE_RECEIPT = "receipt.quantity_above"
    NUMBER_FORMAT = "invoice.number_format"
    FIELD_UNCERTAIN = "reading.uncertain"
    INSTRUCTION_TEXT = "text.instructions"


class RecordRef(Model):
    kind: str  # order, receipt, invoice, supplier, rate
    id: str
    label: str


class Finding(Model):
    code: Code
    severity: Severity
    title: str
    detail: str
    amount_at_risk: int = 0  # paise
    fields: list[str] = Field(default_factory=list)  # paths into the invoice
    records: list[RecordRef] = Field(default_factory=list)
    facts: dict[str, str] = Field(default_factory=dict)
    overlap: str | None = None  # findings that share this key describe the same money

    @property
    def key(self) -> str:
        """Stable identity within one revision of one invoice."""
        return f"{self.code}:{','.join(self.fields)}"
