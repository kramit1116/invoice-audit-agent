import io
import random
from pathlib import Path

import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from invoice_audit.documents.layout import document_lines
from invoice_audit.documents.limits import DocumentRejected, Limits, check_size, sniff
from invoice_audit.documents.reader import DocumentTimeout, read_document
from invoice_audit.synth import scan
from invoice_audit.synth.bill import Case
from invoice_audit.synth.layouts import LAYOUTS


def blank_pdf(pages: int, size: tuple[float, float] = (595, 842)) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=size)
    for _ in range(pages):
        canvas.drawString(50, 400, "word " * 20)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def save(tmp_path: Path, data: bytes, name: str = "file") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_the_type_comes_from_the_content_not_the_name() -> None:
    assert sniff(b"%PDF-1.7 ...") == "pdf"
    for data in (b"MZ\x90\x00", b"<html>", b"PK\x03\x04", b"GIF89a", b""):
        with pytest.raises(DocumentRejected):
            sniff(data)


def test_size_limits() -> None:
    check_size(10, Limits())
    with pytest.raises(DocumentRejected, match="empty"):
        check_size(0, Limits())
    with pytest.raises(DocumentRejected, match="larger than 10 MB"):
        check_size(11 * 1024 * 1024, Limits())


def test_reads_the_text_layer_and_saves_a_page_image(tmp_path: Path, case: Case) -> None:
    pdf, printed = LAYOUTS["train"]["modern"](case.bill, random.Random(1), [])
    document = read_document(save(tmp_path, pdf), tmp_path / "pages")
    text = "\n".join(line.text for line in document_lines(document))
    assert document.pages[0].source == "text"
    assert printed.invoice_number is not None
    assert printed.invoice_number in text
    assert (tmp_path / "pages" / "page-1.png").exists()


@pytest.mark.parametrize("turn", [0, 180])
def test_reads_a_scan_even_upside_down(tmp_path: Path, case: Case, turn: int) -> None:
    pdf, printed = LAYOUTS["train"]["typewriter"](case.bill, random.Random(1), [])
    image = scan.degrade(pdf, random.Random(5)).rotate(turn, expand=True)
    document = read_document(save(tmp_path, scan.as_jpeg(image, 85)), tmp_path / "pages")
    text = "\n".join(line.text for line in document_lines(document))
    assert document.pages[0].source == "ocr"
    assert printed.grand_total is not None
    assert printed.grand_total in text


def test_too_many_pages(tmp_path: Path) -> None:
    with pytest.raises(DocumentRejected, match="more than 5 pages"):
        read_document(save(tmp_path, blank_pdf(6)), tmp_path / "pages")


def test_huge_page(tmp_path: Path) -> None:
    with pytest.raises(DocumentRejected, match="too large"):
        read_document(save(tmp_path, blank_pdf(1, (14000, 14000))), tmp_path / "pages")


def test_huge_image(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    Image.new("1", (9000, 9000)).save(buffer, "PNG")
    with pytest.raises(DocumentRejected, match=r"pixels|bomb"):
        read_document(save(tmp_path, buffer.getvalue()), tmp_path / "pages")


def test_damaged_pdf(tmp_path: Path) -> None:
    with pytest.raises(DocumentRejected, match="damaged"):
        read_document(save(tmp_path, b"%PDF-1.7\ngarbage"), tmp_path / "pages")


def test_a_slow_parse_is_stopped(tmp_path: Path) -> None:
    with pytest.raises(DocumentTimeout):
        read_document(save(tmp_path, blank_pdf(1)), tmp_path / "pages", Limits(seconds=0))


def test_a_missing_tesseract_is_not_called_a_damaged_file(
    tmp_path: Path, case: Case, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_audit.documents.ocr import OcrUnavailable

    pdf, _ = LAYOUTS["train"]["typewriter"](case.bill, random.Random(1), [])
    image = scan.degrade(pdf, random.Random(5))
    path = save(tmp_path, scan.as_jpeg(image, 85))
    monkeypatch.setenv("PATH", str(tmp_path))  # no tesseract here
    with pytest.raises(OcrUnavailable):
        read_document(path, tmp_path / "pages")
