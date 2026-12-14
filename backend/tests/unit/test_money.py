from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoice_audit.money import format_inr, multiply, percent_of, to_paise, to_rupees


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (0, "₹0.00"),
        (5, "₹0.05"),
        (99_999, "₹999.99"),
        (1_00_000, "₹1,000.00"),
        (1_20_450_00, "₹1,20,450.00"),
        (12_34_56_789_01, "₹12,34,56,789.01"),
        (-1_00_000, "-₹1,000.00"),
    ],
)
def test_format_uses_indian_grouping(paise: int, text: str) -> None:
    assert format_inr(paise) == text


def test_half_a_paisa_rounds_up() -> None:
    assert to_paise(Decimal("1.005")) == 101
    assert percent_of(50, Decimal(9)) == 5  # 4.5 paise


def test_multiply_keeps_fractional_unit_prices() -> None:
    assert multiply(Decimal("1000"), Decimal("12.5")) == 12_500


@given(st.integers(min_value=-(10**13), max_value=10**13))
def test_paise_survive_a_round_trip(paise: int) -> None:
    assert to_paise(to_rupees(paise)) == paise
