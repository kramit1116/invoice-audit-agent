"""Draft the message a reviewer may send to the supplier.

Code writes a plain version. A model may reword it, but only numbers that code supplied are allowed
in the result; otherwise the plain version is kept.
"""

import json
import re
from collections.abc import Sequence

from invoice_audit.domain.findings import Code, Finding
from invoice_audit.domain.invoice import Invoice
from invoice_audit.extraction.provider import (
    Message,
    Provider,
    ProviderRefused,
    ProviderUnavailable,
)

# These are about our own checks, so the supplier does not need to hear about them.
_INTERNAL = {Code.FIELD_UNCERTAIN, Code.INSTRUCTION_TEXT, Code.TAX_RATE_UNCHECKED}

_SYSTEM = """\
You reword a short message from an accounts department to a supplier. Keep every point. Keep all
numbers exactly as given and add no new ones. Use plain, polite English. Do not promise payment, do
not accuse anyone, and do not say that anything has been approved or rejected."""

_SCHEMA = {
    "type": "object",
    "properties": {"message": {"type": "string"}},
    "required": ["message"],
    "additionalProperties": False,
}


def plain_note(invoice: Invoice, findings: Sequence[Finding]) -> str | None:
    points = [finding for finding in findings if finding.code not in _INTERNAL]
    if not points:
        return None
    number = invoice.invoice_number or "(number not readable)"
    dated = f" dated {invoice.invoice_date:%d %b %Y}" if invoice.invoice_date else ""
    listed = "\n".join(
        f"{index}. {finding.title}. {finding.detail}" for index, finding in enumerate(points, 1)
    )
    ending = (
        "Please check this point and send a corrected invoice or the supporting document."
        if len(points) == 1
        else "Please check these points and send a corrected invoice or the supporting documents."
    )
    return (
        f"We are checking your invoice {number}{dated} and have a question.\n\n{listed}\n\n{ending}"
    )


def _numbers(text: str) -> set[str]:
    return {found.strip(".,").replace(",", "") for found in re.findall(r"\d[\d,.]*", text)}


def write_note(
    invoice: Invoice, findings: Sequence[Finding], provider: Provider | None
) -> tuple[str | None, str]:
    """Returns the note and who wrote it: 'template' or the model's name."""
    plain = plain_note(invoice, findings)
    if plain is None or provider is None:
        return plain, "template"
    try:
        answer = provider.complete(_SYSTEM, [Message("user", plain)], _SCHEMA)
        text = str(json.loads(answer.text)["message"]).strip()
    except (ProviderUnavailable, ProviderRefused, ValueError, KeyError, TypeError):
        return plain, "template"  # a nicer wording is never worth a failed job
    if _numbers(text) != _numbers(plain):
        return plain, "template"
    return text, provider.name
