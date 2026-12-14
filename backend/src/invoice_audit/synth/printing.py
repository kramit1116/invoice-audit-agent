"""Drawing helpers and number styles shared by the layouts.

A layout draws with a Sheet and reports, as a RawInvoice, exactly which strings it printed. Those
strings are the reading target, both for the evaluation and for later fine-tuning.
"""

import io
import random
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from importlib import resources

from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from invoice_audit.gst.states import STATES
from invoice_audit.money import PAISE

WIDTH, HEIGHT = A4
MARGIN = 36


def register_fonts() -> None:
    if "Hind" in pdfmetrics.getRegisteredFontNames():
        return
    folder = resources.files("invoice_audit.synth").joinpath("fonts")
    for name, file in (("Hind", "Hind-Regular.ttf"), ("Hind-Bold", "Hind-Bold.ttf")):
        with folder.joinpath(file).open("rb") as font:
            pdfmetrics.registerFont(TTFont(name, io.BytesIO(font.read())))


def money(paise: int, style: str = "indian") -> str:
    sign = "-" if paise < 0 else ""
    rupees, rest = divmod(abs(paise), PAISE)
    if style == "plain":
        return f"{sign}{rupees}.{rest:02d}"
    if style == "western":
        return f"{sign}{rupees:,}.{rest:02d}"
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}{','.join([*groups, tail])}.{rest:02d}"


def percent(rate: Decimal) -> str:
    return f"{rate.normalize():f}%"


def day_text(day: date, style: str) -> str:
    return day.strftime(style)


def state_text(code: str, style: str) -> str:
    return style.format(name=STATES[code], code=code)


@dataclass(frozen=True, slots=True)
class Column:
    title: str
    width: float  # share of the table width
    align: str = "left"


class Sheet:
    """A reportlab canvas with the origin at the top left."""

    def __init__(self, rng: random.Random, font: str = "Helvetica") -> None:
        self.buffer = io.BytesIO()
        self.canvas = Canvas(self.buffer, pagesize=A4, invariant=1)
        self.rng = rng
        self.font = font
        self.bold = {"Courier": "Courier-Bold", "Times-Roman": "Times-Bold"}.get(
            font, f"{font}-Bold"
        )

    def text(
        self,
        x: float,
        y: float,
        value: str,
        size: float = 9,
        *,
        bold: bool = False,
        align: str = "left",
        color: Color = black,
    ) -> None:
        self.canvas.setFont(self.bold if bold else self.font, size)
        self.canvas.setFillColor(color)
        draw = {
            "left": self.canvas.drawString,
            "right": self.canvas.drawRightString,
            "centre": self.canvas.drawCentredString,
        }[align]
        draw(x, HEIGHT - y, value)
        self.canvas.setFillColor(black)

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self.canvas.setLineWidth(width)
        self.canvas.line(x0, HEIGHT - y0, x1, HEIGHT - y1)

    def box(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self.canvas.setLineWidth(width)
        self.canvas.rect(x0, HEIGHT - y1, x1 - x0, y1 - y0)

    def fill(self, x0: float, y0: float, x1: float, y1: float, color: Color) -> None:
        self.canvas.setFillColor(color)
        self.canvas.rect(x0, HEIGHT - y1, x1 - x0, y1 - y0, stroke=0, fill=1)
        self.canvas.setFillColor(black)

    def edges(self, columns: list[Column], x0: float, x1: float) -> list[float]:
        edges = [x0]
        for column in columns:
            edges.append(edges[-1] + column.width * (x1 - x0))
        return edges

    def cell(self, edges: list[float], columns: list[Column], index: int, y: float, value: str,
             size: float = 8.5, *, bold: bool = False) -> None:  # fmt: skip
        align = columns[index].align
        x = {
            "left": edges[index] + 4,
            "right": edges[index + 1] - 4,
            "centre": (edges[index] + edges[index + 1]) / 2,
        }[align]
        self.text(x, y, value, size, bold=bold, align=align)

    def row(self, edges: list[float], columns: list[Column], y: float, values: list[str],
            size: float = 8.5, *, bold: bool = False) -> None:  # fmt: skip
        for index, value in enumerate(values):
            if value:
                self.cell(edges, columns, index, y, value, size, bold=bold)

    def finish(self) -> bytes:
        self.canvas.showPage()
        self.canvas.save()
        return self.buffer.getvalue()
