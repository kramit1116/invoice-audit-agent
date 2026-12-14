from invoice_audit.documents.layout import Line, page_lines
from invoice_audit.documents.model import Page, Word
from invoice_audit.domain.invoice import FieldStatus, RawInvoice, RawLine
from invoice_audit.extraction.build import build_extraction
from invoice_audit.extraction.grounding import Grounder


def lines_of(*rows: str, confidence: float | None = None) -> list[Line]:
    """Each row is text; two or more spaces start a new column."""
    words = []
    for index, row in enumerate(rows):
        x = 0.05
        for column in row.split("  "):
            for text in column.split():
                width = 0.011 * len(text)
                words.append(
                    Word(
                        text=text,
                        x0=x,
                        x1=x + width,
                        y0=0.05 + 0.03 * index,
                        y1=0.065 + 0.03 * index,
                        confidence=confidence,
                    )
                )
                x += width + 0.006
            x += 0.05
    page = Page(number=1, width=595, height=842, source="text", words=words)
    return page_lines(page)


def test_columns_are_split_at_wide_gaps() -> None:
    (line,) = lines_of("Hex bolt M10  100 Nos  8.50")
    assert line.text == "Hex bolt M10 | 100 Nos | 8.50"


def test_a_number_is_found_in_its_own_row() -> None:
    lines = lines_of("Bolt  10  5.00  50.00", "Nut  10  2.00  20.00")
    grounder = Grounder(lines)
    match = grounder.find("10", near=1, numeric=True)
    assert match is not None
    assert match.line == 1


def test_a_number_inside_a_description_is_not_a_quantity() -> None:
    grounder = Grounder(lines_of("Hex bolt M10"))
    assert grounder.find("10", numeric=True) is None


def test_equal_amounts_use_different_words() -> None:
    grounder = Grounder(lines_of("Panel  1  500.00  500.00"))
    value = grounder.find("500.00", numeric=True)
    price = grounder.find("500.00", numeric=True)
    assert value is not None
    assert price is not None
    assert price.source.box[0] < value.source.box[0]
    assert grounder.find("500.00", numeric=True) is None


def test_decimal_point_and_sign_matter() -> None:
    grounder = Grounder(lines_of("1,200.00  -0.25"))
    assert grounder.find("120.000", numeric=True) is None
    assert grounder.find("0.25", numeric=True) is None
    assert grounder.find("1200.00", numeric=True) is not None


def test_an_invented_value_is_not_used() -> None:
    raw = RawInvoice(invoice_number="INV-1", grand_total="99,999.00")
    extraction = build_extraction(raw, lines_of("Invoice INV-1", "Total  100.00"), "test")
    assert extraction.invoice.invoice_number == "INV-1"
    assert extraction.invoice.grand_total is None
    assert extraction.fields["grand_total"].status is FieldStatus.UNSUPPORTED


def test_rupee_sign_read_as_a_digit_is_undone_only_when_the_sum_proves_it() -> None:
    page = lines_of("Bolt  10  24.50  2245.00", confidence=0.9)
    raw = RawInvoice(
        lines=[
            RawLine(description="Bolt", quantity="10", unit_price="24.50", taxable_value="2245.00")
        ]
    )
    extraction = build_extraction(raw, page, "test")
    assert extraction.invoice.lines[0].taxable_value == 245_00
    assert "rupee sign" in (extraction.fields["lines.0.taxable_value"].note or "")


def test_a_wrong_sum_on_a_digital_page_is_never_changed() -> None:
    page = lines_of("Bolt  10  24.50  2245.00")
    raw = RawInvoice(
        lines=[
            RawLine(description="Bolt", quantity="10", unit_price="24.50", taxable_value="2245.00")
        ]
    )
    assert build_extraction(raw, page, "test").invoice.lines[0].taxable_value == 2245_00


def scanned(price: str, value: str) -> tuple[object, object, str | None]:
    page = lines_of(f"Bolt  10  {price}  {value}", "Total  9.99", confidence=0.9)
    raw = RawInvoice(
        lines=[RawLine(quantity="10", unit_price=price, taxable_value=value)], grand_total="9.99"
    )
    extraction = build_extraction(raw, page, "test")
    line = extraction.invoice.lines[0]
    return line.unit_price_paise, line.taxable_value, extraction.fields["lines.0.unit_price"].note


def test_a_lost_decimal_point_is_restored_when_the_sum_proves_it() -> None:
    price, value, note = scanned("3175", "317.50")
    assert (price, value) == (31_75, 317_50)
    assert "decimal point was lost" in (note or "")


def test_an_unproved_amount_without_a_point_is_not_trusted() -> None:
    assert scanned("3175", "999.99")[0] is None
    assert scanned("3175", "31750")[:2] == (None, None)
