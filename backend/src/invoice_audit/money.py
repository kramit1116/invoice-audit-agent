"""Money as integer paise. Quantities and rates as Decimal. Floats are never used."""

from decimal import ROUND_HALF_UP, Decimal

PAISE = 100


def to_paise(rupees: Decimal) -> int:
    """Convert a rupee amount to paise, rounding half up."""
    return int((rupees * PAISE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_rupees(paise: int) -> Decimal:
    return (Decimal(paise) / PAISE).quantize(Decimal("0.01"))


def multiply(quantity: Decimal, unit_price_paise: Decimal) -> int:
    """Line value in paise. The unit price may have fractions of a paisa."""
    return int((quantity * unit_price_paise).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def percent_of(paise: int, rate: Decimal) -> int:
    return int((Decimal(paise) * rate / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_inr(paise: int) -> str:
    """Format with Indian digit grouping, for example 12045000 -> '₹1,20,450.00'."""
    sign = "-" if paise < 0 else ""
    rupees, rest = divmod(abs(paise), PAISE)
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}₹{','.join([*groups, tail])}.{rest:02d}"
