"""GSTIN structure and check character."""

import re
from dataclasses import dataclass

from invoice_audit.gst.states import STATES

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_SHAPE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


@dataclass(frozen=True, slots=True)
class GstinCheck:
    ok: bool
    problem: str | None = None


def check_character(first_fourteen: str) -> str:
    """Base-36 Luhn check character over the first 14 characters."""
    total = 0
    for index, char in enumerate(first_fourteen):
        product = _ALPHABET.index(char) * (1 + index % 2)
        total += product // 36 + product % 36
    return _ALPHABET[(36 - total % 36) % 36]


def check_gstin(value: str) -> GstinCheck:
    if len(value) != 15:
        return GstinCheck(False, f"has {len(value)} characters instead of 15")
    if not _SHAPE.match(value):
        return GstinCheck(False, "does not follow the state, PAN, number, Z, check pattern")
    if value[:2] not in STATES:
        return GstinCheck(False, f"starts with {value[:2]}, which is not a state code")
    expected = check_character(value[:14])
    if value[14] != expected:
        return GstinCheck(
            False, f"ends with {value[14]} but the check character should be {expected}"
        )
    return GstinCheck(True)


def state_code(gstin: str) -> str | None:
    code = gstin[:2]
    return code if code in STATES else None
