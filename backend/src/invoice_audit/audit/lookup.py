"""Choose the records that belong to an invoice. Where they are stored is someone else's concern."""

import re
from collections.abc import Sequence
from typing import Protocol

from invoice_audit.domain.invoice import Invoice
from invoice_audit.domain.records import (
    GoodsReceipt,
    PastInvoice,
    PurchaseOrder,
    Records,
    Supplier,
)

_LOOK_ALIKES = str.maketrans("OQILSBZG", "00115826")


def order_key(number: str) -> str:
    """The digits that identify an order: 'TPL/PO/25-26/0418' becomes '25260418'.

    The prefix is the same on every order, and it is where scans go wrong most ('P0O'). Parts that
    are mostly digits are kept, so a wrong digit still leads to no order.
    """
    parts = re.split(r"[^A-Z0-9]+", number.upper())
    digits = [part for part in parts if sum(char.isdigit() for char in part) * 2 > len(part)]
    return "".join(part.translate(_LOOK_ALIKES) for part in digits)


class RecordSource(Protocol):
    def company_gstins(self) -> dict[str, str]: ...

    def suppliers(self) -> list[Supplier]: ...

    def orders_with_key(self, key: str) -> Sequence[PurchaseOrder]: ...

    def receipts_for(self, order_number: str) -> list[GoodsReceipt]: ...

    def past_invoices(self, supplier_gstin: str) -> list[PastInvoice]: ...


def find_records(invoice: Invoice, source: RecordSource) -> Records:
    suppliers = source.suppliers()
    order = _find_order(invoice, source)
    on_file = {supplier.gstin for supplier in suppliers}
    supplier = invoice.supplier_gstin if invoice.supplier_gstin in on_file else None
    if supplier is None and order is not None:
        supplier = order.supplier_gstin  # the printed GSTIN is wrong or unreadable
    return Records(
        company_gstins=source.company_gstins(),
        suppliers=suppliers,
        order=order,
        receipts=source.receipts_for(order.number) if order else [],
        past_invoices=source.past_invoices(supplier) if supplier else [],
    )


def _find_order(invoice: Invoice, source: RecordSource) -> PurchaseOrder | None:
    if invoice.po_number is None:
        return None
    key = order_key(invoice.po_number)
    candidates = source.orders_with_key(key) if key else []
    exact = [order for order in candidates if order.number == invoice.po_number]
    if exact:
        return exact[0]
    return candidates[0] if len(candidates) == 1 else None


class RecordSet:
    """Records held in memory, for the evaluation and tests."""

    def __init__(self, records: Records) -> None:
        self._records = records

    def company_gstins(self) -> dict[str, str]:
        return self._records.company_gstins

    def suppliers(self) -> list[Supplier]:
        return self._records.suppliers

    def orders_with_key(self, key: str) -> Sequence[PurchaseOrder]:
        order = self._records.order
        return [order] if order and order_key(order.number) == key else []

    def receipts_for(self, order_number: str) -> list[GoodsReceipt]:
        return [item for item in self._records.receipts if item.order_number == order_number]

    def past_invoices(self, supplier_gstin: str) -> list[PastInvoice]:
        return [p for p in self._records.past_invoices if p.supplier_gstin == supplier_gstin]
