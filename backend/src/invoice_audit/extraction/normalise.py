"""Turn printed strings into typed values. Returns None when a string is not a valid value."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from invoice_audit.gst.gstin import check_gstin
from invoice_audit.gst.states import parse_state
from invoice_audit.money import to_paise

_DATE_STYLES = (
    "%d-%m-%Y", "%d-%m-%y", "%d-%b-%Y", "%d-%b-%y", "%d-%B-%Y", "%d-%B-%y", "%Y-%m-%d",
    "%b-%d-%Y", "%B-%d-%Y",
)  # fmt: skip
_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?|-?\.\d+")
_EARLIEST, _LATEST = date(2017, 7, 1), date(2100, 1, 1)  # GST began on 1 July 2017


def parse_number(text: str) -> Decimal | None:
    """Read '₹1,20,450.00', 'Rs. 450', '(0.25)' or '18%'."""
    cleaned = re.sub(r"(?i)\b(rs|inr)\b\.?|₹|%", " ", text).strip()
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    found = _NUMBER.findall(re.sub(r"(?<=[-+])\s+", "", cleaned))
    if len(found) != 1:
        return None
    try:
        value = Decimal(found[0].replace(",", ""))
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_paise(text: str) -> int | None:
    value = parse_number(text)
    return None if value is None else to_paise(value)


def parse_unit_price(text: str) -> Decimal | None:
    """Unit prices may have fractions of a paisa, so they stay Decimal."""
    value = parse_number(text)
    return None if value is None else value * 100


def parse_date(text: str) -> date | None:
    """Day comes before month, as Indian invoices print it."""
    cleaned = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"(?<=\d)(?=[A-Za-z])|(?<=[A-Za-z])(?=\d)", "-", cleaned)  # '01Jan 2026'
    cleaned = re.sub(r"[\s./,-]+", "-", cleaned).strip("-")
    for style in _DATE_STYLES:
        try:
            day = datetime.strptime(cleaned, style).date()  # noqa: DTZ007 - a date has no zone
        except ValueError:
            continue
        if _EARLIEST <= day < _LATEST:
            return day
    return None


def parse_rate(text: str) -> Decimal | None:
    """A tax percent. Anything above 50 is an amount from the wrong column."""
    value = parse_number(text)
    return value if value is not None and 0 <= value <= 50 else None


# The GSTIN pattern says which positions are letters. A scan often confuses these pairs.
_TO_DIGIT = str.maketrans("OQDILSBZG", "000115826")
_TO_LETTER = str.maketrans("01258", "OIZSB")


def _fit_gstin(compact: str) -> str:
    """Turn look-alike characters back where the pattern allows only a digit or only a letter."""
    return "".join(
        (
            compact[:2].translate(_TO_DIGIT),
            compact[2:7].translate(_TO_LETTER),
            compact[7:11].translate(_TO_DIGIT),
            compact[11].translate(_TO_LETTER),
            compact[12],
            compact[13].translate(_TO_LETTER),
            compact[14],
        )
    )


def parse_gstin(text: str, *, scanned: bool = False) -> str | None:
    """Keep the GSTIN as printed, even when it is wrong; the audit reports that.

    For scans only, characters that the pattern rules out are turned back (a 2 where only Z fits).
    Tesseract also splits one letter into two now and then; a 16-character reading is shortened
    only if that gives a correct check character. Neither step can turn one valid number into
    another, and a wrong digit stays wrong. A scan with any other length is a reading problem, not
    proof of a wrong GSTIN, so it gives None.
    """
    compact = re.sub(r"[^0-9A-Z]", "", text.upper())
    if not 12 <= len(compact) <= 18:
        return None
    if not scanned:
        return compact
    if re.search(r"[0-9A-Z][^0-9A-Z\s-]+[0-9A-Z]", text.upper()):
        return None  # a character in the middle was read as a bracket or similar
    if len(compact) == 15:
        return _fit_gstin(compact)
    if len(compact) == 16:
        shorter = (_fit_gstin(compact[:i] + compact[i + 1 :]) for i in range(16))
        return next((value for value in shorter if check_gstin(value).ok), None)
    return None


def parse_hsn(text: str) -> str | None:
    digits = re.sub(r"\D", "", text)
    return digits if 4 <= len(digits) <= 8 else None


def parse_place(text: str) -> str | None:
    """A state. Text with a PIN code is an address from somewhere else on the page."""
    return None if re.search(r"\b\d{6}\b", text) else parse_state(text)


def parse_text(text: str) -> str | None:
    cleaned = " ".join(text.split()).strip(" :|")
    return cleaned or None


def parse_reference(text: str) -> str | None:
    """Invoice and order numbers: no spaces, upper case."""
    cleaned = re.sub(r"\s+", "", text).strip(":#|.").upper()
    return cleaned if any(char.isdigit() for char in cleaned) else None
