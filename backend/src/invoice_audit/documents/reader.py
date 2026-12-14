"""Turn a file into words and page images.

`read_document` starts a child process with a time and a memory limit, because PDF and image
parsers are the code most exposed to hostile input.
"""

import json
import resource
import subprocess
import sys
from pathlib import Path

from PIL import Image

from invoice_audit.documents import ocr, pdf
from invoice_audit.documents.limits import DocumentRejected, Kind, Limits, sniff
from invoice_audit.documents.model import Document, Page

_MIN_TEXT_WORDS = 15  # fewer than this and the page is treated as a picture
_DISPLAY_WIDTH = 1400


class DocumentTimeout(RuntimeError):
    """Parsing took too long. It may work on a less busy machine, so it can be retried."""


def read_document(path: Path, image_dir: Path, limits: Limits | None = None) -> Document:
    limits = limits or Limits()
    image_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "invoice_audit.documents.reader",
        str(path),
        str(image_dir),
        json.dumps([limits.max_pages, limits.max_pixels, limits.seconds, limits.memory_bytes]),
    ]
    try:
        done = subprocess.run(  # noqa: S603 - our own module, no shell
            command, capture_output=True, timeout=limits.seconds, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise DocumentTimeout(f"Reading the document took over {limits.seconds} s.") from error
    if done.returncode == 4:
        raise ocr.OcrUnavailable(done.stdout.decode())
    if done.returncode == 3:
        raise DocumentRejected(done.stdout.decode())
    if done.returncode != 0:
        raise DocumentRejected("The file is damaged or could not be opened.")
    return Document.model_validate_json(done.stdout)


def _child(path: str, image_dir: str, options: str) -> int:
    max_pages, max_pixels, seconds, memory = json.loads(options)
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    Image.MAX_IMAGE_PIXELS = max_pixels
    limits = Limits(max_pages=max_pages, max_pixels=max_pixels, seconds=seconds)
    try:
        document = _read(Path(path), Path(image_dir), limits)
    except (DocumentRejected, Image.DecompressionBombError) as error:
        sys.stdout.write(str(error))
        return 3
    except ocr.OcrUnavailable as error:
        sys.stdout.write(str(error))
        return 4
    sys.stdout.write(document.model_dump_json())
    return 0


def _read(path: Path, image_dir: Path, limits: Limits) -> Document:
    with path.open("rb") as file:
        kind = sniff(file.read(16))
    if kind == "pdf":
        return _read_pdf(path, image_dir, limits)
    with Image.open(path, formats=["PNG", "JPEG"]) as image:
        if image.width * image.height > limits.max_pixels:
            raise DocumentRejected("The image has too many pixels.")
        image.load()
        page = _scan(image, 1, image_dir, limits)
    return Document(kind=kind, pages=[page])


def _read_pdf(path: Path, image_dir: Path, limits: Limits) -> Document:
    kind: Kind = "pdf"
    document = pdf.open_pdf(str(path))
    if len(document) > limits.max_pages:
        raise DocumentRejected(f"The file has more than {limits.max_pages} pages.")
    pages = []
    for number, page in enumerate(document, start=1):
        width, height = page.get_size()
        if (width / 72 * pdf.RENDER_DPI) * (height / 72 * pdf.RENDER_DPI) > limits.max_pixels:
            raise DocumentRejected(f"Page {number} is too large.")
        words = pdf.page_words(page)
        image = pdf.render(page)
        if len(words) < _MIN_TEXT_WORDS:
            pages.append(_scan(image, number, image_dir, limits))
            continue
        _save(image, image_dir, number)
        pages.append(Page(number=number, width=width, height=height, source="text", words=words))
    return Document(kind=kind, pages=pages)


def _scan(image: Image.Image, number: int, image_dir: Path, limits: Limits) -> Page:
    grey, angle = ocr.straighten(ocr.prepare(image))
    words = ocr.read_words(grey, timeout=limits.seconds)
    if ocr.mean_confidence(words) < 0.6 and (turn := ocr.quarter_turn(grey, limits.seconds)):
        grey, angle = ocr.straighten(grey.rotate(-turn, expand=True, fillcolor=255))
        words = ocr.read_words(grey, timeout=limits.seconds)
        angle += turn
    _save(grey, image_dir, number)
    return Page(
        number=number,
        width=grey.width,
        height=grey.height,
        source="ocr",
        words=words,
        rotation=angle,
    )


def _save(image: Image.Image, image_dir: Path, number: int) -> None:
    """Keep the page as the reviewer will see it: the straightened one, so boxes line up."""
    shown = image.copy()
    shown.thumbnail((_DISPLAY_WIDTH, _DISPLAY_WIDTH * 2))
    shown.save(image_dir / f"page-{number}.png", optimize=True)


if __name__ == "__main__":
    sys.exit(_child(*sys.argv[1:4]))
