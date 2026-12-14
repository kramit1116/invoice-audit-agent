"""Compare what was read with what was printed."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

from invoice_audit.domain.invoice import Invoice, RawInvoice, RawLine
from invoice_audit.extraction.build import parse_field, typed_name

HEADER_FIELDS = [name for name in RawInvoice.model_fields if name != "lines"]
LINE_FIELDS = list(RawLine.model_fields)
KEY_LINE_FIELDS = ("quantity", "unit_price", "taxable_value")  # what makes a line "correct"


def truth(printed: RawInvoice) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Typed values of the printed strings, through the same parsers the reader's output uses."""

    def typed(name: str, text: str | None) -> Any:
        return None if text is None else parse_field(name, text)

    header = {name: typed(name, getattr(printed, name)) for name in HEADER_FIELDS}
    lines = [
        {name: typed(name, getattr(line, name)) for name in LINE_FIELDS} for line in printed.lines
    ]
    return header, lines


def same(name: str, expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is actual
    if name in {"supplier_name", "buyer_name", "description"}:
        return fuzz.ratio(str(expected).lower(), str(actual).lower()) >= 95
    if name == "hsn":
        return str(expected) == str(actual)
    if name == "unit":
        return str(expected).lower() == str(actual).lower()
    return bool(expected == actual)


@dataclass(slots=True)
class FieldScore:
    correct: int = 0
    wrong: int = 0  # a value was given and it is not the right one
    missed: int = 0  # nothing usable was given

    def add(self, expected: Any, actual: Any, ok: bool) -> None:
        if ok:
            self.correct += 1
        elif actual is None:
            self.missed += 1
        elif expected is not None or actual is not None:
            self.wrong += 1

    @property
    def accuracy(self) -> float:
        total = self.correct + self.wrong + self.missed
        return self.correct / total if total else 0.0


@dataclass(slots=True)
class ReadingScore:
    fields: dict[str, FieldScore] = field(default_factory=lambda: defaultdict(FieldScore))
    lines: Counter[str] = field(default_factory=Counter)
    perfect: int = 0
    documents: int = 0

    def add(self, printed: RawInvoice, invoice: Invoice) -> bool:
        header, expected_lines = truth(printed)
        all_right = True
        for name, expected in header.items():
            actual = getattr(invoice, typed_name(name))
            ok = same(name, expected, actual)
            all_right &= ok
            if expected is not None or not ok:
                self.fields[name].add(expected, actual, ok)
        all_right &= self._add_lines(expected_lines, invoice)
        self.documents += 1
        self.perfect += all_right
        return all_right

    def _add_lines(self, expected: list[dict[str, Any]], invoice: Invoice) -> bool:
        """A line counts as found when quantity, price and value are all right."""
        remaining = [
            {name: getattr(line, typed_name(name)) for name in LINE_FIELDS}
            for line in invoice.lines
        ]
        given = len(remaining)
        found = 0
        for line in expected:
            hit = next(
                (
                    other
                    for other in remaining
                    if all(same(name, line[name], other[name]) for name in KEY_LINE_FIELDS)
                ),
                None,
            )
            if hit is None:
                continue
            remaining.remove(hit)
            found += 1
            for name in LINE_FIELDS:
                if line[name] is not None:
                    self.fields[f"line.{name}"].add(
                        line[name], hit[name], same(name, line[name], hit[name])
                    )
        self.lines["found"] += found
        self.lines["expected"] += len(expected)
        self.lines["given"] += given
        return found == len(expected) == given

    @property
    def line_precision(self) -> float:
        return self.lines["found"] / self.lines["given"] if self.lines["given"] else 0.0

    @property
    def line_recall(self) -> float:
        return self.lines["found"] / self.lines["expected"] if self.lines["expected"] else 0.0

    @property
    def line_f1(self) -> float:
        p, r = self.line_precision, self.line_recall
        return 2 * p * r / (p + r) if p + r else 0.0
