"""Pair invoice lines with order lines."""

from collections.abc import Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz, utils

from invoice_audit.domain.invoice import InvoiceLine
from invoice_audit.domain.records import OrderLine

THRESHOLD = 0.6


@dataclass(frozen=True, slots=True)
class LineMatch:
    invoice_index: int
    order_line_no: int | None
    score: float


def similarity(line: InvoiceLine, order_line: OrderLine) -> float:
    """0 to 1. Description counts most; a matching HSN heading supports it."""
    text = (
        fuzz.token_sort_ratio(
            line.description, order_line.description, processor=utils.default_process
        )
        / 100
        if line.description
        else 0.0
    )
    if not line.hsn:
        return text
    same_heading = line.hsn[:4] == order_line.hsn[:4]
    return 0.8 * text + 0.2 * same_heading


def match_lines(
    lines: Sequence[InvoiceLine], order_lines: Sequence[OrderLine]
) -> tuple[LineMatch, ...]:
    """Take the best remaining pair first. Each order line is used at most once.

    Invoices have a handful of lines, so this simple method is enough; an optimal assignment would
    only differ when two descriptions are nearly the same.
    """
    pairs = sorted(
        (
            (similarity(line, order_line), index, order_line.line_no)
            for index, line in enumerate(lines)
            for order_line in order_lines
        ),
        key=lambda pair: (-pair[0], pair[1], pair[2]),
    )
    chosen: dict[int, tuple[int, float]] = {}
    used: set[int] = set()
    for score, index, line_no in pairs:
        if score < THRESHOLD:
            break
        if index not in chosen and line_no not in used:
            chosen[index] = (line_no, score)
            used.add(line_no)
    return tuple(
        LineMatch(index, *chosen[index]) if index in chosen else LineMatch(index, None, 0.0)
        for index in range(len(lines))
    )
