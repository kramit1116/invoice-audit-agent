"""Find where a string is printed. A value that cannot be found is not trusted."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from invoice_audit.documents.layout import Line
from invoice_audit.documents.model import Word
from invoice_audit.domain.invoice import Source

Key = Callable[[str], str]

# The second form is a currency sign that a scan turned into a letter, as in 'T28.00'.
_STARTS_LIKE_A_NUMBER = re.compile(
    r"^(?:(?:rs\.?|inr|[^0-9a-z])*\d|[a-z]\d[\d,]*\.\d\d$)", re.IGNORECASE
)
_FUZZY_MINIMUM = 90


def _text_key(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def _number_key(text: str) -> str:
    """Digits with sign and decimal point, so that 1,200.00 and 120.000 stay different.

    A word such as M10 is part of a description and is not the number 10.
    """
    if not _STARTS_LIKE_A_NUMBER.match(text):
        return ""
    return re.sub(r"[^0-9.\-]", "", text).strip(".")


@dataclass(frozen=True, slots=True)
class Match:
    line: int
    words: tuple[Word, ...]
    page: int

    @property
    def source(self) -> Source:
        return Source(
            page=self.page,
            box=(
                min(word.x0 for word in self.words),
                min(word.y0 for word in self.words),
                max(word.x1 for word in self.words),
                max(word.y1 for word in self.words),
            ),
            text=" ".join(word.text for word in self.words),
        )

    @property
    def confidence(self) -> float | None:
        known = [word.confidence for word in self.words if word.confidence is not None]
        return min(known) if known else None


class Grounder:
    """Looks strings up in the words of a document. Each word is used as a source only once."""

    def __init__(self, lines: Sequence[Line]) -> None:
        self._lines = lines
        self._used: set[int] = set()

    def find(
        self, text: str, *, near: int | None = None, numeric: bool = False, claim: bool = True
    ) -> Match | None:
        """`near` is a line index to search from, so that a quantity is found in its own row.

        `claim` marks the words as used. It is off for text that did not parse: an amount given in
        place of a rate must not take the words away from the amount itself.
        """
        key: Key = _number_key if numeric else _text_key
        wanted = key(text)
        if not wanted:
            return None
        order = range(len(self._lines))
        by_distance = order if near is None else sorted(order, key=lambda i: abs(i - near))
        found = next((m for i in by_distance if (m := self._in_line(i, wanted, key))), None)
        if found is None and not numeric:
            found = self._fuzzy(text, wanted)
        if found is not None and claim:
            self._used.update(id(word) for word in found.words)
        return found

    def _in_line(self, index: int, wanted: str, key: Key) -> Match | None:
        """Right to left: in a table row the rightmost match is the amount column."""
        line = self._lines[index]
        words = [word for word in line.words if id(word) not in self._used]
        keys = [key(word.text) for word in words]
        for start in range(len(words) - 1, -1, -1):
            joined = ""
            for end in range(start, len(words)):
                joined += keys[end]
                if joined == wanted and keys[start]:
                    chosen = tuple(w for w, k in zip(words, keys, strict=True) if k)
                    first = sum(1 for k in keys[:start] if k)
                    count = sum(1 for k in keys[start : end + 1] if k)
                    return Match(index, chosen[first : first + count], line.page)
                if not wanted.startswith(joined):
                    break
        if len(wanted) >= 5 and key is _text_key:  # label and value printed without a space
            for word, word_key in zip(words, keys, strict=True):
                if word_key.endswith(wanted):
                    return Match(index, (word,), line.page)
        return None

    def _fuzzy(self, text: str, wanted: str) -> Match | None:
        """Names and descriptions may differ from the page by a character or wrap over lines."""
        if len(wanted) < 8:
            return None
        best: tuple[float, int, int] | None = None
        for index, line in enumerate(self._lines):
            for number, cell in enumerate(line.cells):
                if any(id(word) in self._used for word in cell.words):
                    continue
                score = fuzz.ratio(wanted, _text_key(cell.text))
                if score >= _FUZZY_MINIMUM and (best is None or score > best[0]):
                    best = (score, index, number)
        if best is None:
            return None
        line = self._lines[best[1]]
        return Match(best[1], tuple(line.cells[best[2]].words), line.page)
