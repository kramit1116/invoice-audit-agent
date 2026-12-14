"""Reasons to read a document again.

Wrong sums count as a doubt because a misread column shows up as one. If the invoice itself is
wrong, the second reading simply says the same and the audit reports it.
"""

from invoice_audit.domain.invoice import Extraction, FieldStatus, Invoice
from invoice_audit.gst.gstin import check_gstin
from invoice_audit.money import multiply

_EXPECTED = (
    "supplier_gstin",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "po_number",
    "grand_total",
)
# A wrong answer in these does not stop any check that matters.
_MINOR = ("unit", "gst_rate", "cgst_rate", "sgst_rate", "igst_rate", "taxable_total", "round_off")
_TOLERANCE = 100  # paise


def find_doubts(extraction: Extraction) -> list[str]:
    doubts = []
    for path, info in extraction.fields.items():
        if path.split(".")[-1] in _MINOR:
            continue
        if info.status is FieldStatus.UNSUPPORTED:
            doubts.append(f"{path}: {info.raw!r} is not printed in the document.")
        elif info.status is FieldStatus.UNREADABLE:
            doubts.append(f"{path}: {info.raw!r} is not a valid value for this field.")
        elif info.status is FieldStatus.MISSING and path in _EXPECTED:
            doubts.append(f"{path}: is null, but invoices normally print it. Look again.")
    return doubts + _arithmetic(extraction.invoice)


def _arithmetic(invoice: Invoice) -> list[str]:
    if not invoice.lines:
        return ["lines: is empty. Copy the rows of the goods table."]
    doubts = []
    for index, line in enumerate(invoice.lines):
        if line.quantity is None or line.unit_price_paise is None or line.taxable_value is None:
            doubts.append(f"lines.{index}: quantity, unit_price and taxable_value are all needed.")
        elif abs(multiply(line.quantity, line.unit_price_paise) - line.taxable_value) > _TOLERANCE:
            doubts.append(
                f"lines.{index}: quantity times unit_price is not taxable_value. Check that each "
                "was copied from the right column. Keep them if they are printed like that."
            )
    values = [line.taxable_value for line in invoice.lines]
    if invoice.grand_total is None or any(value is None for value in values):
        return doubts
    total = sum(value for value in values if value is not None)
    if invoice.tax_total is None:
        doubts.append("taxes: is empty. Copy the tax totals printed below the table.")
    elif (
        abs(total + invoice.tax_total + (invoice.round_off or 0) - invoice.grand_total) > _TOLERANCE
    ):
        doubts.append(
            "grand_total: the rows plus taxes do not add up to it. Check for a missing row and "
            "check the tax amounts. Keep them if they are printed like that."
        )
    return doubts


def doubtful_gstins(invoice: Invoice) -> list[str]:
    """Not a reason to ask a model to 'fix' the number, but a reason to use a second reader."""
    values = {"supplier_gstin": invoice.supplier_gstin, "buyer_gstin": invoice.buyer_gstin}
    return [name for name, value in values.items() if value and not check_gstin(value).ok]
