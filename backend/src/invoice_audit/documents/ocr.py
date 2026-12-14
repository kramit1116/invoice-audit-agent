"""Straighten a scanned page and read it with Tesseract."""

import csv
import io
import subprocess

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from invoice_audit.documents.model import Word

_LEVEL_WORD = "5"
_TARGET_WIDTH = 2480  # A4 at 300 dpi
_SOFTEN = 1.0  # blur radius that hides scanner speckle without closing the letters


class OcrUnavailable(RuntimeError):
    """Tesseract is not installed. The server is misconfigured; the file is not at fault."""


def prepare(image: Image.Image) -> Image.Image:
    """Grey, evenly lit and at a size that suits Tesseract.

    Enlarging to 300 dpi and softening raised the share of printed strings found on the generated
    train and dev scans from 0.86 to 0.89. A median filter or enlarging alone made it worse.
    """
    grey = ImageOps.exif_transpose(image).convert("L")
    if grey.width < _TARGET_WIDTH * 0.9:
        scale = _TARGET_WIDTH / grey.width
        grey = grey.resize((_TARGET_WIDTH, round(grey.height * scale)), Image.Resampling.LANCZOS)
    return ImageOps.autocontrast(grey.filter(ImageFilter.GaussianBlur(_SOFTEN)), cutoff=1)


def skew_angle(grey: Image.Image, limit: float = 4.0) -> float:
    """Angle that makes the rows of text line up best.

    When text is level, row sums swing between full lines and empty gaps, so their variance is
    highest.
    """
    small = grey.copy()
    small.thumbnail((800, 1200))
    ink = ImageOps.invert(small)

    def score(angle: float) -> float:
        rows = np.asarray(ink.rotate(angle, Image.Resampling.BILINEAR), dtype=np.float32).sum(
            axis=1
        )
        return float(np.var(np.diff(rows)))

    coarse = max(np.arange(-limit, limit + 0.01, 0.5), key=lambda a: score(float(a)))
    fine = max(np.arange(coarse - 0.4, coarse + 0.41, 0.1), key=lambda a: score(float(a)))
    return round(float(fine), 2)


def straighten(grey: Image.Image) -> tuple[Image.Image, float]:
    angle = skew_angle(grey)
    if abs(angle) < 0.15:
        return grey, 0.0
    return grey.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255), angle


def _tesseract(image: Image.Image, *args: str, timeout: float) -> str:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    command = ["tesseract", "stdin", "stdout", "--dpi", "300", *args]
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, no shell, input goes through stdin
            command, input=buffer.getvalue(), capture_output=True, timeout=timeout, check=True
        )
    except FileNotFoundError as error:
        raise OcrUnavailable("Tesseract is not installed on this machine.") from error
    return done.stdout.decode("utf-8", "replace")


def quarter_turn(grey: Image.Image, timeout: float) -> int:
    """0, 90, 180 or 270: how far the page must turn clockwise to be upright."""
    try:
        report = _tesseract(grey, "--psm", "0", timeout=timeout)
    except subprocess.CalledProcessError:  # too little text to tell
        return 0
    for line in report.splitlines():
        if line.startswith("Rotate:"):
            return int(line.split(":")[1])
    return 0


def read_words(grey: Image.Image, timeout: float) -> list[Word]:
    table = _tesseract(grey, "-l", "eng", "--psm", "4", "tsv", timeout=timeout)
    words = []
    for row in csv.DictReader(io.StringIO(table), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row["text"] or "").strip("|[]_—~¥ ") if row["level"] == _LEVEL_WORD else ""
        confidence = float(row["conf"]) / 100
        if not any(char.isalnum() or char in "#%&" for char in text):  # specks and rules
            continue
        left, top = int(row["left"]), int(row["top"])
        words.append(
            Word(
                text=text,
                x0=left / grey.width,
                y0=top / grey.height,
                x1=(left + int(row["width"])) / grey.width,
                y1=(top + int(row["height"])) / grey.height,
                confidence=round(confidence, 3),
            )
        )
    return words


def mean_confidence(words: list[Word]) -> float:
    return sum(word.confidence or 0 for word in words) / len(words) if words else 0.0
