"""Words on a page, whatever they came from."""

from typing import Literal

from pydantic import BaseModel


class Word(BaseModel):
    """Coordinates are fractions of the page size, with the origin at the top left."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float | None = None  # 0 to 1, only for OCR

    @property
    def middle(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def height(self) -> float:
        return self.y1 - self.y0


class Page(BaseModel):
    number: int
    width: float
    height: float
    source: Literal["text", "ocr"]
    words: list[Word]
    rotation: float = 0.0  # degrees the scan was turned to straighten it


class Document(BaseModel):
    kind: Literal["pdf", "png", "jpeg"]
    pages: list[Page]
