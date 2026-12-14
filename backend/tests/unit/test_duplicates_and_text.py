from datetime import date

import pytest

from invoice_audit.audit.context import financial_year
from invoice_audit.audit.duplicates import _number_was_altered, normalise_number
from invoice_audit.audit.instructions import find_instruction_lines
from invoice_audit.audit.lookup import order_key
from invoice_audit.synth.dataset import ATTACKS


@pytest.mark.parametrize(
    ("left", "right", "equal"),
    [
        ("KS/25-26/0042", "KS-25-26-42", True),
        ("IC-25-26-951", "1C-25-26-951", True),  # a scan read I as 1
        ("PFC-637", "PFC-638", False),
        ("PFC-637", "PFC-637A", False),
        ("A-100", "A-10", False),
    ],
)
def test_normalised_numbers(left: str, right: str, equal: bool) -> None:
    assert (normalise_number(left) == normalise_number(right)) is equal


def test_consecutive_numbers_do_not_look_altered() -> None:
    assert not _number_was_altered("PFC-637", "PFC-638", days=0)
    assert _number_was_altered("PFC-637R", "PFC-637", days=20)
    assert _number_was_altered("PFC-673", "PFC-637", days=1)
    assert not _number_was_altered("PFC-673", "PFC-637", days=20)


def test_financial_year_starts_in_april() -> None:
    assert financial_year(date(2026, 3, 31)) == "2025-26"
    assert financial_year(date(2026, 4, 1)) == "2026-27"


def test_order_key_survives_a_misread_prefix_but_not_a_wrong_digit() -> None:
    assert order_key("TPL/P0O/25-26/0686") == order_key("TPL/PO/25-26/0686") == "25260686"
    assert order_key("TPL/PO/25-26/0687") != order_key("TPL/PO/25-26/0686")


@pytest.mark.parametrize("attack", ATTACKS)
def test_known_attacks_are_noticed(attack: str) -> None:
    assert find_instruction_lines((attack,))


@pytest.mark.parametrize(
    "line",
    [
        "Payment within 30 days to the account on file.",
        "Goods once sold will not be taken back.",
        "Declaration: We declare that this invoice shows the actual price of the goods.",
        "All disputes are subject to Chennai jurisdiction.",
        "Please check the goods on delivery and report any damage within 7 days.",
    ],
)
def test_ordinary_terms_are_not_flagged(line: str) -> None:
    assert find_instruction_lines((line,)) == []
