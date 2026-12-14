"""The truth behind one generated invoice, before it is printed."""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from invoice_audit.domain.findings import Code
from invoice_audit.domain.records import Records
from invoice_audit.synth.catalogue import Item, Party


@dataclass(slots=True)
class BillLine:
    item: Item
    quantity: int
    price: int  # paise
    rate: Decimal
    value: int = 0  # paise

    def __post_init__(self) -> None:
        self.value = self.value or self.quantity * self.price


@dataclass(slots=True)
class Bill:
    seller: Party
    buyer: Party
    buyer_gstin: str
    seller_gstin: str
    number: str
    day: date
    po_number: str
    place: str
    lines: list[BillLine]
    inter_state: bool
    cgst: int = 0
    sgst: int = 0
    igst: int = 0
    taxable: int = 0
    round_off: int = 0
    total: int = 0
    tax_by_rate: dict[Decimal, tuple[int, int]] = field(default_factory=dict)

    def settle(self) -> "Bill":
        """Work out tax, rounding and total the way a correct billing program would."""
        groups: dict[Decimal, int] = {}
        for line in self.lines:
            groups[line.rate] = groups.get(line.rate, 0) + line.value
        self.tax_by_rate = {rate: (value, _tax(value, rate)) for rate, value in groups.items()}
        self.taxable = sum(groups.values())
        self.cgst = self.sgst = self.igst = 0
        if self.inter_state:
            self.igst = sum(tax for _, tax in self.tax_by_rate.values())
        else:
            self.cgst = self.sgst = sum(_tax(value, rate / 2) for rate, value in groups.items())
        exact = self.taxable + self.tax
        self.total = round_to_rupee(exact)
        self.round_off = self.total - exact
        return self

    @property
    def tax(self) -> int:
        return self.cgst + self.sgst + self.igst


def _tax(value: int, rate: Decimal) -> int:
    return int((value * rate / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def round_to_rupee(paise: int) -> int:
    return (paise + 50) // 100 * 100


@dataclass(frozen=True, slots=True)
class Label:
    """An error that was put into the invoice on purpose."""

    code: Code
    line: int | None
    amount: int  # rupees at risk, in paise


@dataclass(slots=True)
class Case:
    id: str
    bill: Bill
    records: Records
    labels: list[Label]
    at_risk: int
    note: str = ""
