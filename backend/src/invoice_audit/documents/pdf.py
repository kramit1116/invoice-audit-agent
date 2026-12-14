"""Read the text layer of a PDF page and render pages, with pdfium."""

import ctypes

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from invoice_audit.documents.model import Word

RENDER_DPI = 200


def open_pdf(path: str) -> pdfium.PdfDocument:
    return pdfium.PdfDocument(path)


def page_words(page: pdfium.PdfPage) -> list[Word]:
    """Split the text layer into words at white space and at visible gaps."""
    width, height = page.get_size()
    textpage = page.get_textpage()
    words: list[Word] = []
    chars: list[tuple[str, tuple[float, float, float, float]]] = []

    def flush() -> None:
        if chars:
            boxes = [box for _, box in chars]
            words.append(
                Word(
                    text="".join(char for char, _ in chars),
                    x0=min(box[0] for box in boxes) / width,
                    y0=1 - max(box[3] for box in boxes) / height,
                    x1=max(box[2] for box in boxes) / width,
                    y1=1 - min(box[1] for box in boxes) / height,
                )
            )
            chars.clear()

    for index in range(textpage.count_chars()):
        char = chr(pdfium_c.FPDFText_GetUnicode(textpage, index))
        if char.isspace() or not char.isprintable():
            flush()
            continue
        box = _loose_box(textpage, index)
        if chars:
            last = chars[-1][1]
            size = max(last[3] - last[1], 1.0)
            if (
                box[0] - last[2] > 0.3 * size
                or box[0] < last[0] - size
                or abs(box[1] - last[1]) > size
            ):
                flush()
        chars.append((char, box))
    flush()
    return words


def _loose_box(textpage: pdfium.PdfTextPage, index: int) -> tuple[float, float, float, float]:
    """Box as tall as the font, so that words on one line have the same height."""
    rect = pdfium_c.FS_RECTF()
    if not pdfium_c.FPDFText_GetLooseCharBox(textpage, index, ctypes.byref(rect)):
        left, bottom, right, top = textpage.get_charbox(index)
        return left, bottom, right, top
    return rect.left, rect.bottom, rect.right, rect.top


def render(page: pdfium.PdfPage, dpi: int = RENDER_DPI) -> Image.Image:
    image: Image.Image = page.render(scale=dpi / 72).to_pil()
    return image.convert("RGB")
