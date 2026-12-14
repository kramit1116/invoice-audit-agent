"""Make orders, receipts, earlier invoices and the invoice under test from one random seed."""

import random
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from invoice_audit.domain.records import (
    GoodsReceipt,
    OrderLine,
    PastInvoice,
    PurchaseOrder,
    ReceiptLine,
    Records,
    Supplier,
)
from invoice_audit.gst.rates import load_rates
from invoice_audit.synth.bill import Bill, BillLine, Case
from invoice_audit.synth.catalogue import BRANCHES, SELLERS, Item, Seller

START, END = date(2025, 6, 2), date(2026, 3, 20)


def standard_rate(item: Item, day: date) -> Decimal:
    period = load_rates().lookup(item.hsn, day)
    if period is None:
        raise LookupError(f"no rate for {item.hsn} on {day}")
    return period.rates[0].rate


def _financial_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100}-{(start + 1) % 100}"


def invoice_number(seller: Seller, serial: int, day: date) -> str:
    return seller.number_style.format(fy=_financial_year(day), yy=day.year % 100, n=serial)


class CaseFactory:
    """Builds a correct case. Errors are added afterwards by synth.errors."""

    def __init__(self, seed: int, prefix: str) -> None:
        self.random = random.Random(seed)  # noqa: S311 - repeatable data, not security
        self.prefix = prefix
        self.count = 0
        self.order_serial = self.random.randint(200, 900)

    def make(self) -> Case:
        rng = self.random
        self.count += 1
        self.order_serial += rng.randint(1, 4)
        seller = rng.choice(SELLERS)
        branch = rng.choices(BRANCHES, weights=[3, 1])[0]
        ordered_on = START + timedelta(days=rng.randrange((END - START).days))
        order = self._order(seller, branch.gstin, ordered_on)
        serial = rng.randint(101, 1900)

        in_two_parts = rng.random() < 0.4 and all(line.quantity % 2 == 0 for line in order.lines)
        day = ordered_on + timedelta(days=rng.randint(4, 14))
        past = self._unrelated(seller, serial, day)
        receipts = [self._receipt(order, day, 1, 2 if in_two_parts else 1)]
        quantities = {line.line_no: int(line.quantity) for line in order.lines}
        if in_two_parts:
            # A lawful repeat: the first half was billed earlier for exactly the same total.
            quantities = {key: value // 2 for key, value in quantities.items()}
            first = self._bill(seller, branch, order, quantities, serial, day)
            past.append(self._register(first, "first-half", order.number, quantities))
            serial += rng.randint(3, 30)
            day += timedelta(days=rng.randint(12, 30))
            receipts.append(self._receipt(order, day, 2, 2))

        bill = self._bill(seller, branch, order, quantities, serial, day)
        records = Records(
            company_gstins={party.gstin: party.address[1].split(",")[0] for party in BRANCHES},
            suppliers=[Supplier(gstin=s.party.gstin, name=s.party.name) for s in SELLERS],
            order=order,
            receipts=receipts,
            past_invoices=past,
        )
        return Case(f"{self.prefix}-{self.count:04d}", bill, records, [], 0)

    def _order(self, seller: Seller, buyer_gstin: str, day: date) -> PurchaseOrder:
        rng = self.random
        items = rng.sample(seller.items, rng.randint(1, len(seller.items)))
        lines = [
            OrderLine(
                line_no=number,
                description=item.description,
                hsn=item.hsn,
                quantity=Decimal(rng.choice(item.quantities)),
                unit=item.unit,
                unit_price_paise=Decimal(self._price(item)),
            )
            for number, item in enumerate(items, start=1)
        ]
        return PurchaseOrder(
            number=f"TPL/PO/{_financial_year(day)}/{self.order_serial:04d}",
            supplier_gstin=seller.party.gstin,
            buyer_gstin=buyer_gstin,
            order_date=day,
            lines=lines,
        )

    def _price(self, item: Item) -> int:
        paise = self.random.randint(item.low * 100, item.high * 100)
        step = 25 if item.high < 100 else 500 if item.high < 5000 else 5000
        return paise // step * step

    def _receipt(self, order: PurchaseOrder, day: date, part: int, parts: int) -> GoodsReceipt:
        return GoodsReceipt(
            number=f"GRN-{order.number[-4:]}-{part}",
            order_number=order.number,
            receipt_date=day + timedelta(days=1),
            lines=[
                ReceiptLine(order_line_no=line.line_no, quantity_accepted=line.quantity / parts)
                for line in order.lines
            ],
        )

    def _bill(
        self,
        seller: Seller,
        branch: object,
        order: PurchaseOrder,
        quantities: dict[int, int],
        serial: int,
        day: date,
    ) -> Bill:
        buyer = next(party for party in BRANCHES if party is branch)
        items = {item.description: item for item in seller.items}
        lines = [
            BillLine(
                item=items[line.description],
                quantity=quantities[line.line_no],
                price=int(line.unit_price_paise),
                rate=standard_rate(items[line.description], day),
            )
            for line in order.lines
        ]
        return Bill(
            seller=seller.party,
            buyer=buyer,
            buyer_gstin=buyer.gstin,
            seller_gstin=seller.party.gstin,
            number=invoice_number(seller, serial, day),
            day=day,
            po_number=order.number,
            place=buyer.state,
            lines=lines,
            inter_state=seller.party.state != buyer.state,
        ).settle()

    def _register(
        self, bill: Bill, key: str, order_number: str | None, billed: dict[int, int]
    ) -> PastInvoice:
        return PastInvoice(
            id=f"{self.prefix}-{self.count:04d}-{key}",
            supplier_gstin=bill.seller.gstin,
            invoice_number=bill.number,
            invoice_date=bill.day,
            grand_total=bill.total,
            order_number=order_number,
            billed={line: Decimal(quantity) for line, quantity in billed.items()},
        )

    def _unrelated(self, seller: Seller, serial: int, day: date) -> list[PastInvoice]:
        """Other invoices from this supplier, so that a duplicate has to stand out."""
        rng = self.random
        past = []
        for index in range(rng.randint(2, 5)):
            earlier = day - timedelta(days=rng.randint(5, 60))
            past.append(
                PastInvoice(
                    id=f"{self.prefix}-{self.count:04d}-other-{index + 1}",
                    supplier_gstin=seller.party.gstin,
                    invoice_number=invoice_number(seller, serial - rng.randint(2, 90), earlier),
                    invoice_date=earlier,
                    grand_total=rng.randint(2_000, 400_000) * 100,
                    order_number=f"TPL/PO/{_financial_year(earlier)}/{rng.randint(1, 150):04d}",
                )
            )
        return past

    def register_copy(self, case: Case, bill: Bill) -> None:
        """Put an earlier copy of this bill in the register."""
        order = case.records.order
        assert order is not None  # noqa: S101 - generated cases always have one here
        billed = {
            line.line_no: next(
                b.quantity for b in bill.lines if b.item.description == line.description
            )
            for line in order.lines
        }
        case.records.past_invoices.append(
            self._register(replace(bill), "original", order.number, billed)
        )
