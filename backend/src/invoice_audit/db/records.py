"""Company records and the invoice register, read and written through SQLAlchemy."""

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from invoice_audit.audit.lookup import order_key
from invoice_audit.db.models import (
    CompanyRegistration,
    GoodsReceiptRow,
    PurchaseOrderRow,
    RegisterEntry,
    SupplierRow,
)
from invoice_audit.domain.records import (
    GoodsReceipt,
    OrderLine,
    PastInvoice,
    PurchaseOrder,
    ReceiptLine,
    Records,
    Supplier,
)


class DatabaseRecords:
    """RecordSource for one invoice. Only invoices registered before it count as earlier."""

    def __init__(self, db: Session, invoice_id: uuid.UUID | None = None) -> None:
        self._db = db
        self._invoice_id = invoice_id

    def company_gstins(self) -> dict[str, str]:
        return {row.gstin: row.name for row in self._db.scalars(select(CompanyRegistration))}

    def suppliers(self) -> list[Supplier]:
        rows = self._db.scalars(select(SupplierRow).order_by(SupplierRow.gstin))
        return [Supplier(gstin=row.gstin, name=row.name) for row in rows]

    def orders_with_key(self, key: str) -> Sequence[PurchaseOrder]:
        rows = self._db.scalars(select(PurchaseOrderRow).where(PurchaseOrderRow.key == key))
        return [to_order(row) for row in rows]

    def receipts_for(self, order_number: str) -> list[GoodsReceipt]:
        rows = self._db.scalars(
            select(GoodsReceiptRow)
            .where(GoodsReceiptRow.order_number == order_number)
            .order_by(GoodsReceiptRow.receipt_date, GoodsReceiptRow.number)
        )
        return [
            GoodsReceipt(
                number=row.number,
                order_number=row.order_number,
                receipt_date=row.receipt_date,
                lines=[ReceiptLine.model_validate(line) for line in row.lines],
            )
            for row in rows
        ]

    def past_invoices(self, supplier_gstin: str) -> list[PastInvoice]:
        query = select(RegisterEntry).where(
            RegisterEntry.supplier_gstin == supplier_gstin, RegisterEntry.active
        )
        if self._invoice_id is not None:
            own = select(RegisterEntry.registered_at).where(
                RegisterEntry.invoice_id == self._invoice_id
            )
            query = query.where(
                RegisterEntry.invoice_id.is_distinct_from(self._invoice_id),
                RegisterEntry.registered_at
                <= func.coalesce(own.scalar_subquery(), func.clock_timestamp()),
            )
        rows = self._db.scalars(query.order_by(RegisterEntry.registered_at, RegisterEntry.id))
        return [
            PastInvoice(
                id=row.id,
                supplier_gstin=row.supplier_gstin,
                invoice_number=row.invoice_number,
                invoice_date=row.invoice_date,
                grand_total=row.grand_total,
                order_number=row.order_number,
                billed={int(line): Decimal(str(value)) for line, value in row.billed.items()},
            )
            for row in rows
        ]


def to_order(row: PurchaseOrderRow) -> PurchaseOrder:
    return PurchaseOrder(
        number=row.number,
        supplier_gstin=row.supplier_gstin,
        buyer_gstin=row.buyer_gstin,
        order_date=row.order_date,
        lines=[OrderLine.model_validate(line) for line in row.lines],
    )


def import_records(db: Session, records: Records) -> None:
    """Load records, skipping what is already there."""

    def add(table: type[object], rows: list[dict[str, object]]) -> None:
        if rows:
            db.execute(insert(table).values(rows).on_conflict_do_nothing())

    add(CompanyRegistration, [{"gstin": g, "name": n} for g, n in records.company_gstins.items()])
    add(SupplierRow, [{"gstin": s.gstin, "name": s.name} for s in records.suppliers])
    if records.order is not None:
        order = records.order.model_dump(mode="json")
        add(
            PurchaseOrderRow,
            [
                {
                    "number": records.order.number,
                    "key": order_key(records.order.number),
                    "supplier_gstin": records.order.supplier_gstin,
                    "buyer_gstin": records.order.buyer_gstin,
                    "order_date": records.order.order_date,
                    "lines": order["lines"],
                }
            ],
        )
    add(
        GoodsReceiptRow,
        [
            {
                "number": receipt.number,
                "order_number": receipt.order_number,
                "receipt_date": receipt.receipt_date,
                "lines": receipt.model_dump(mode="json")["lines"],
            }
            for receipt in records.receipts
        ],
    )
    add(
        RegisterEntry,
        [
            {
                "id": past.id,
                "supplier_gstin": past.supplier_gstin,
                "invoice_number": past.invoice_number,
                "invoice_date": past.invoice_date,
                "grand_total": past.grand_total,
                "order_number": past.order_number,
                "billed": {str(line): str(value) for line, value in past.billed.items()},
            }
            for past in records.past_invoices
        ],
    )
