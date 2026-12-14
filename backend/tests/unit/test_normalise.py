from datetime import date
from decimal import Decimal

import pytest

from invoice_audit.extraction.normalise import (
    parse_date,
    parse_gstin,
    parse_hsn,
    parse_number,
    parse_paise,
    parse_rate,
    parse_reference,
)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("₹1,20,450.00", 1_20_450_00),
        ("Rs. 450", 450_00),
        ("INR 1,234.5", 1_234_50),
        ("-0.25", -25),
        ("- 0.25", -25),
        ("(0.25)", -25),
        ("", None),
        ("nil", None),
        ("10 x 20", None),  # two numbers: refuse to guess
    ],
)
def test_parse_paise(text: str, value: int | None) -> None:
    assert parse_paise(text) == value


@pytest.mark.parametrize(
    "text",
    ["04/11/2025", "04.11.2025", "4-Nov-25", "04 Nov 2025", "4th November 2025", "04Nov 2025",
     "2025-11-04", "Nov 4, 2025"],
)  # fmt: skip
def test_dates_are_read_day_first(text: str) -> None:
    assert parse_date(text) == date(2025, 11, 4)


@pytest.mark.parametrize("text", ["31/02/2025", "hello", "01/01/1999", "2025"])
def test_impossible_dates_are_refused(text: str) -> None:
    assert parse_date(text) is None


def test_a_rate_above_fifty_is_an_amount_from_the_wrong_column() -> None:
    assert parse_rate("18%") == Decimal(18)
    assert parse_rate("3,026.25") is None


def test_gstin_is_kept_as_printed_on_a_digital_page() -> None:
    assert parse_gstin("29 ZZZCT4107K1ZH") == "29ZZZCT4107K1ZH"
    assert parse_gstin("292ZZCT4107K1ZH") == "292ZZCT4107K1ZH"


def test_scanned_gstin_look_alikes_are_turned_back() -> None:
    assert parse_gstin("292ZZCT4107K1ZH", scanned=True) == "29ZZZCT4107K1ZH"
    assert parse_gstin("29Z2ZZCT4107K1ZH", scanned=True) == "29ZZZCT4107K1ZH"


def test_scanned_gstin_with_a_wrong_digit_stays_wrong() -> None:
    assert parse_gstin("292ZZCT4108K1ZH", scanned=True) == "29ZZZCT4108K1ZH"


def test_scanned_gstin_with_a_lost_character_is_unreadable() -> None:
    assert parse_gstin("29ZZZCT410K1ZH", scanned=True) is None


def test_codes_and_references() -> None:
    assert parse_hsn("8536 20 30") == "85362030"
    assert parse_hsn("85") is None
    assert parse_reference(": pfc-637.") == "PFC-637"
    assert parse_reference("Dated") is None
    assert parse_number("10 Nos") == Decimal(10)
