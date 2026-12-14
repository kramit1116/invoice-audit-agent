from datetime import date
from decimal import Decimal

from invoice_audit.gst.rates import load_rates


def rates_on(hsn: str, day: date) -> set[Decimal]:
    period = load_rates().lookup(hsn, day)
    assert period is not None
    return {allowed.rate for allowed in period.rates}


def test_rate_changes_on_22_september_2025() -> None:
    assert rates_on("8415", date(2025, 9, 21)) == {Decimal(28)}
    assert rates_on("8415", date(2025, 9, 22)) == {Decimal(18)}


def test_six_digit_entry_wins_over_heading_and_longer_codes_match() -> None:
    assert rates_on("48191010", date(2025, 10, 1)) == {Decimal(5)}


def test_unknown_heading_or_old_date_has_no_answer() -> None:
    assert load_rates().lookup("0101", date(2025, 10, 1)) is None
    assert load_rates().lookup("8415", date(2025, 3, 31)) is None
    assert load_rates().lookup("84", date(2025, 10, 1)) is None


def test_periods_of_each_heading_do_not_overlap_or_leave_gaps() -> None:
    table = load_rates()
    for heading in table.headings:
        days = [date(2025, 4, 1), date(2025, 9, 21), date(2025, 9, 22), date(2026, 12, 1)]
        for day in days:
            covering = [p for p in table._by_heading[heading] if p.covers(day)]
            assert len(covering) == 1, (heading, day)
