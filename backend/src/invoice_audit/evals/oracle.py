"""Build an Extraction straight from the printed strings, as a perfect reader would."""

from invoice_audit.domain.invoice import (
    Extraction,
    FieldInfo,
    FieldStatus,
    Invoice,
    InvoiceLine,
    RawInvoice,
)
from invoice_audit.evals.scoring import truth
from invoice_audit.extraction.build import typed_name


def perfect_reading(printed: RawInvoice) -> Extraction:
    header, lines = truth(printed)
    return Extraction(
        invoice=Invoice(
            **{typed_name(name): value for name, value in header.items()},
            lines=[
                InvoiceLine(**{typed_name(name): value for name, value in line.items()})
                for line in lines
            ],
        ),
        fields={
            path: FieldInfo(
                raw=text, status=FieldStatus.OK if text is not None else FieldStatus.MISSING
            )
            for path, text in printed.items()
        },
        reader="perfect",
    )
