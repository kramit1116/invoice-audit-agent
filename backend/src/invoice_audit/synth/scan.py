"""Make a clean PDF look like something that went through an office scanner or a phone."""

import io
import random

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageEnhance, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def degrade(pdf: bytes, rng: random.Random) -> Image.Image:
    """Render at scanner resolution, then add tilt, blur, uneven light and speckle."""
    page = pdfium.PdfDocument(pdf)[0]
    image: Image.Image = page.render(scale=200 / 72).to_pil().convert("L")
    image = image.rotate(rng.uniform(-2.0, 2.0), Image.Resampling.BICUBIC, fillcolor=250)
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.9)))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.7, 1.0))

    noise = np.random.default_rng(rng.randrange(2**32))
    pixels = np.asarray(image, dtype=np.float32)
    height, width = pixels.shape
    shade = np.linspace(0, rng.uniform(-22, 22), width, dtype=np.float32)
    pixels = pixels + shade + noise.normal(0, rng.uniform(3, 9), (height, width))
    specks = noise.random((height, width)) < rng.uniform(0.0001, 0.0006)
    pixels[specks] = 40
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


def as_jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, dpi=(200, 200))
    return buffer.getvalue()


def as_pdf(image: Image.Image, quality: int) -> bytes:
    """A PDF with a picture and no text layer, as most office scanners produce."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=1)
    canvas.drawImage(ImageReader(io.BytesIO(as_jpeg(image, quality))), 0, 0, *A4)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()
