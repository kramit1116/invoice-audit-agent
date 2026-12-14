"""Rebuild lines and columns from word positions."""

from dataclasses import dataclass, field
from itertools import pairwise

from invoice_audit.documents.model import Document, Page, Word


@dataclass(slots=True)
class Cell:
    """Words on one line with no column gap between them."""

    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    @property
    def x0(self) -> float:
        return self.words[0].x0

    @property
    def x1(self) -> float:
        return self.words[-1].x1

    @property
    def centre(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass(slots=True)
class Line:
    page: int
    words: list[Word] = field(default_factory=list)
    cells: list[Cell] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " | ".join(cell.text for cell in self.cells)

    @property
    def middle(self) -> float:
        return sum(word.middle for word in self.words) / len(self.words)


def _same_line(line: list[Word], word: Word) -> bool:
    last = line[-1]
    overlap = min(last.y1, word.y1) - max(last.y0, word.y0)
    return overlap > 0.5 * min(last.height, word.height)


def _group_words(words: list[Word]) -> list[list[Word]]:
    """Attach each word, left to right, to the open line it overlaps most recently."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.x0, w.y0)):
        candidates = [line for line in lines if _same_line(line, word)]
        if candidates:
            min(candidates, key=lambda line: abs(line[-1].middle - word.middle)).append(word)
        else:
            lines.append([word])
    return sorted(lines, key=lambda line: sum(w.middle for w in line) / len(line))


def _split_cells(words: list[Word], aspect: float) -> list[Cell]:
    """Start a new cell where the gap is clearly wider than a space.

    Text height is the yardstick because it does not depend on the letters; `aspect` converts it to
    a fraction of the page width. OCR boxes fit the ink, so they are shorter than font boxes.
    """
    heights = sorted(word.height for word in words)
    tall = heights[len(heights) * 3 // 4]
    factor = 0.85 if words[0].confidence is None else 1.3
    cells = [Cell([words[0]])]
    for before, word in pairwise(words):
        if word.x0 - before.x1 > factor * tall * aspect:
            cells.append(Cell([word]))
        else:
            cells[-1].words.append(word)
    return cells


def page_lines(page: Page) -> list[Line]:
    aspect = page.height / page.width
    return [
        Line(page.number, words, _split_cells(words, aspect)) for words in _group_words(page.words)
    ]


def document_lines(document: Document) -> list[Line]:
    return [line for page in document.pages for line in page_lines(page)]
