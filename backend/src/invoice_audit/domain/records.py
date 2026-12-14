"""Records the company already has: orders, goods receipts, suppliers and past invoices."""

from datetime import date
from decimal import Decimal

from pydantic import Field

from invoice_audit.domain.base import Model


class Supplier(Model):
    gstin: str
    name: str


class OrderLine(Model):
    line_no: int
    description: str
    hsn: str
    quantity: Decimal
    unit: str
    unit_price_paise: Decimal


class PurchaseOrder(Model):
    number: str
    supplier_gstin: str
    buyer_gstin: str
    order_date: date
    lines: list[OrderLine]


class ReceiptLine(Model):
    order_line_no: int
    quantity_accepted: Decimal


class GoodsReceipt(Model):
    number: str
    order_number: str
    receipt_date: date
    lines: list[ReceiptLine]


class PastInvoice(Model):
    """An invoice already in the register, with the quantity it billed per order line."""

    id: str
    supplier_gstin: str | None
    invoice_number: str | None
    invoice_date: date | None
    grand_total: int | None
    order_number: str | None = None
    billed: dict[int, Decimal] = Field(default_factory=dict)


class Records(Model):
    """Everything the audit may look at for one invoice."""

    company_gstins: dict[str, str]  # GSTIN -> branch name
    suppliers: list[Supplier] = Field(default_factory=list)
    order: PurchaseOrder | None = None
    receipts: list[GoodsReceipt] = Field(default_factory=list)
    past_invoices: list[PastInvoice] = Field(default_factory=list)
