"""Layouts used while developing the readers."""

import random

from reportlab.lib.colors import Color, HexColor

from invoice_audit.domain.invoice import RawInvoice, RawLine
from invoice_audit.synth.bill import Bill
from invoice_audit.synth.printing import (
    MARGIN,
    WIDTH,
    Column,
    Sheet,
    day_text,
    money,
    percent,
    register_fonts,
    state_text,
)

Printed = tuple[bytes, RawInvoice]
RIGHT = WIDTH - MARGIN


def _tax_fields(bill: Bill, style: str, *, with_rates: bool) -> dict[str, str]:
    """Tax strings. A rate is printed next to the amount only when the whole invoice has one rate."""
    single = next(iter(bill.tax_by_rate)) if len(bill.tax_by_rate) == 1 else None
    fields: dict[str, str] = {}
    if bill.inter_state:
        fields["igst_amount"] = money(bill.igst, style)
        if with_rates and single is not None:
            fields["igst_rate"] = percent(single)
    else:
        fields["cgst_amount"] = money(bill.cgst, style)
        fields["sgst_amount"] = money(bill.sgst, style)
        if with_rates and single is not None:
            fields["cgst_rate"] = fields["sgst_rate"] = percent(single / 2)
    return fields


def ledger(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Boxed layout in the style of common desktop accounting programs."""
    sheet = Sheet(rng, "Helvetica")
    date_text = day_text(bill.day, "%d-%b-%y")
    sheet.text(WIDTH / 2, 40, "Tax Invoice", 12, bold=True, align="centre")
    top, middle = 52, 330
    sheet.box(MARGIN, top, RIGHT, 790)
    sheet.line(middle, top, middle, 232)

    y = 66.0
    sheet.text(MARGIN + 5, y, bill.seller.name, 10, bold=True)
    for part in bill.seller.address:
        y += 12
        sheet.text(MARGIN + 5, y, part)
    sheet.text(MARGIN + 5, y + 12, f"GSTIN/UIN: {bill.seller_gstin}")
    sheet.text(
        MARGIN + 5, y + 24, f"State Name : {state_text(bill.seller.state, '{name}, Code : {code}')}"
    )
    sheet.line(MARGIN, 136, middle, 136)
    y = 148
    sheet.text(MARGIN + 5, y, "Buyer (Bill to)", 8)
    sheet.text(MARGIN + 5, y + 12, bill.buyer.name, 10, bold=True)
    for index, part in enumerate(bill.buyer.address):
        sheet.text(MARGIN + 5, y + 24 + 12 * index, part)
    sheet.text(MARGIN + 5, y + 48, f"GSTIN/UIN : {bill.buyer_gstin}")
    place = state_text(bill.place, "{name}")
    sheet.text(MARGIN + 5, y + 60, f"Place of Supply : {place}")

    grid = [
        ("Invoice No.", bill.number, "Dated", date_text),
        ("Delivery Note", f"DC-{rng.randint(100, 999)}", "Mode/Terms of Payment", "30 Days"),
        ("Buyer's Order No.", bill.po_number, "Dispatched through", "By Road"),
    ]
    for index, (label_a, value_a, label_b, value_b) in enumerate(grid):
        y = 64 + index * 30
        half = (middle + RIGHT) / 2
        sheet.text(middle + 4, y, label_a, 8)
        sheet.text(middle + 4, y + 12, value_a, 9, bold=True)
        sheet.text(half + 4, y, label_b, 8)
        sheet.text(half + 4, y + 12, value_b, 9, bold=True)
        sheet.line(middle, y + 18, RIGHT, y + 18)
        sheet.line(half, y - 12, half, y + 18)

    columns = [
        Column("Sl No.", 0.06, "centre"),
        Column("Description of Goods", 0.40),
        Column("HSN/SAC", 0.12, "centre"),
        Column("Quantity", 0.13, "right"),
        Column("Rate", 0.11, "right"),
        Column("per", 0.06, "centre"),
        Column("Amount", 0.12, "right"),
    ]
    edges = sheet.edges(columns, MARGIN, RIGHT)
    sheet.line(MARGIN, 232, RIGHT, 232)
    sheet.row(edges, columns, 244, [column.title for column in columns], 8)
    sheet.line(MARGIN, 250, RIGHT, 250)
    lines = []
    y = 264.0
    for number, line in enumerate(bill.lines, start=1):
        quantity = f"{line.quantity} {line.item.unit}"
        sheet.row(edges, columns, y, [
            str(number), line.item.description, line.item.hsn, quantity, money(line.price),
            line.item.unit, money(line.value),
        ])  # fmt: skip
        lines.append(RawLine(
            description=line.item.description, hsn=line.item.hsn, quantity=str(line.quantity),
            unit=line.item.unit, unit_price=money(line.price), taxable_value=money(line.value),
        ))  # fmt: skip
        y += 18
    sheet.line(edges[6], y - 8, RIGHT, y - 8)
    sheet.cell(edges, columns, 6, y + 4, money(bill.taxable))
    y += 22
    tax = _tax_fields(bill, "indian", with_rates=True)
    for name in ("cgst", "sgst", "igst"):
        if f"{name}_amount" in tax:
            rate = tax.get(f"{name}_rate")
            sheet.text(
                edges[2] - 8,
                y,
                f"{name.upper()}{f' @ {rate}' if rate else ''}",
                bold=True,
                align="right",
            )
            sheet.cell(edges, columns, 6, y, tax[f"{name}_amount"])
            y += 15
    if bill.round_off:
        sheet.text(edges[2] - 8, y, "Round Off", bold=True, align="right")
        sheet.cell(edges, columns, 6, y, money(bill.round_off))
        y += 15
    bottom = max(y + 10, 470)
    for edge in edges[1:-1]:
        sheet.line(edge, 232, edge, bottom)
    sheet.line(MARGIN, bottom, RIGHT, bottom)
    sheet.text(edges[2] - 8, bottom + 14, "Total", bold=True, align="right")
    sheet.text(RIGHT - 4, bottom + 14, f"Rs. {money(bill.total)}", 10, bold=True, align="right")
    sheet.line(MARGIN, bottom + 20, RIGHT, bottom + 20)

    if len(bill.tax_by_rate) > 1:
        # With mixed rates the program prints a rate table instead of a rate per line.
        y = bottom + 36
        small = [Column("HSN/SAC", 0.3), Column("Taxable Value", 0.25, "right"),
                 Column("GST Rate", 0.2, "right"), Column("Tax Amount", 0.25, "right")]  # fmt: skip
        small_edges = sheet.edges(small, MARGIN, RIGHT)
        sheet.row(small_edges, small, y, [column.title for column in small], 8)
        for index, line in enumerate(bill.lines):
            y += 13
            sheet.row(small_edges, small, y, [
                line.item.hsn, money(line.value), percent(line.rate),
                money(int(line.value * line.rate / 100)),
            ], 8)  # fmt: skip
            lines[index].gst_rate = percent(line.rate)
        bottom = y
    y = bottom + 40
    for text in [
        *note,
        "Declaration: We declare that this invoice shows the actual price of the goods.",
    ]:
        sheet.text(MARGIN + 5, y, text, 8)
        y += 11
    sheet.text(RIGHT - 6, 770, f"for {bill.seller.name}", 8, bold=True, align="right")
    sheet.text(RIGHT - 6, 784, "Authorised Signatory", 8, align="right")
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name, supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin,
        invoice_number=bill.number, invoice_date=date_text, po_number=bill.po_number,
        place_of_supply=place, lines=lines, taxable_total=money(bill.taxable),
        round_off=money(bill.round_off) if bill.round_off else None,
        grand_total=money(bill.total), **tax,
    )  # fmt: skip


def modern(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Open layout with a coloured heading row and the rate on each line."""
    sheet = Sheet(rng, "Helvetica")
    accent = rng.choice([HexColor("#1f4e5f"), HexColor("#5b3a29"), HexColor("#2d4a2b")])
    white = Color(1, 1, 1)
    sheet.text(MARGIN, 58, bill.seller.name, 15, bold=True, color=accent)
    for index, part in enumerate(bill.seller.address):
        sheet.text(MARGIN, 73 + 11 * index, part, 8)
    sheet.text(MARGIN, 97, f"GSTIN: {bill.seller_gstin}", 8.5, bold=True)
    sheet.text(RIGHT, 58, "INVOICE", 18, align="right", color=accent)
    date_text = day_text(bill.day, "%d/%m/%Y")
    meta = [
        ("Invoice number", bill.number),
        ("Invoice date", date_text),
        ("PO reference", bill.po_number),
    ]
    for index, (label, value) in enumerate(meta):
        sheet.text(RIGHT - 190, 78 + 14 * index, label, 8.5)
        sheet.text(RIGHT, 78 + 14 * index, value, 8.5, bold=True, align="right")
    sheet.line(MARGIN, 126, RIGHT, 126, 1.2)
    sheet.text(MARGIN, 142, "Billed to", 8, color=accent)
    sheet.text(MARGIN, 155, bill.buyer.name, 10, bold=True)
    for index, part in enumerate(bill.buyer.address):
        sheet.text(MARGIN, 167 + 11 * index, part, 8.5)
    sheet.text(MARGIN, 190, f"GSTIN: {bill.buyer_gstin}", 8.5)
    place = state_text(bill.place, "{name} ({code})")
    sheet.text(330, 142, "Place of supply", 8, color=accent)
    sheet.text(330, 155, place, 9)

    columns = [
        Column("Item", 0.38), Column("HSN", 0.12), Column("Qty", 0.08, "right"),
        Column("Unit", 0.08), Column("Unit price", 0.12, "right"), Column("GST", 0.08, "right"),
        Column("Taxable value", 0.14, "right"),
    ]  # fmt: skip
    edges = sheet.edges(columns, MARGIN, RIGHT)
    sheet.fill(MARGIN, 210, RIGHT, 228, accent)
    for index, column in enumerate(columns):
        x = edges[index] + 4 if column.align == "left" else edges[index + 1] - 4
        sheet.text(x, 222, column.title, 8.5, bold=True, align=column.align, color=white)
    lines = []
    y = 243.0
    for line in bill.lines:
        hsn = line.item.hsn[:6]
        values = [line.item.description, hsn, str(line.quantity), line.item.unit,
                  money(line.price), percent(line.rate), money(line.value)]  # fmt: skip
        sheet.row(edges, columns, y, values)
        sheet.line(MARGIN, y + 6, RIGHT, y + 6, 0.3)
        lines.append(RawLine(description=values[0], hsn=hsn, quantity=values[2], unit=values[3],
                             unit_price=values[4], gst_rate=values[5], taxable_value=values[6]))  # fmt: skip
        y += 20
    tax = _tax_fields(bill, "indian", with_rates=False)
    rows = [("Taxable amount", money(bill.taxable))]
    rows += [
        (name.upper(), tax[f"{name}_amount"])
        for name in ("cgst", "sgst", "igst")
        if f"{name}_amount" in tax
    ]
    if bill.round_off:
        rows.append(("Rounding", money(bill.round_off)))
    y += 10
    for label, value in rows:
        sheet.text(RIGHT - 190, y, label)
        sheet.text(RIGHT - 4, y, value, align="right")
        y += 15
    sheet.line(RIGHT - 195, y - 6, RIGHT, y - 6, 1)
    sheet.text(RIGHT - 190, y + 8, "Total due (INR)", 10.5, bold=True)
    sheet.text(RIGHT - 4, y + 8, money(bill.total), 10.5, bold=True, align="right")
    y += 50
    sheet.text(MARGIN, y, "Payment within 30 days to the account on file.", 8)
    for text in note:
        y += 12
        sheet.text(MARGIN, y, text, 8)
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name, supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin, invoice_number=bill.number,
        invoice_date=date_text, po_number=bill.po_number, place_of_supply=place, lines=lines,
        taxable_total=money(bill.taxable),
        round_off=money(bill.round_off) if bill.round_off else None,
        grand_total=money(bill.total), **tax,
    )  # fmt: skip


def typewriter(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Fixed-width layout from an old billing program."""
    sheet = Sheet(rng, "Courier")
    size = 8.5
    sheet.text(WIDTH / 2, 46, bill.seller.name.upper(), 12, bold=True, align="centre")
    sheet.text(WIDTH / 2, 59, ", ".join(bill.seller.address), size, align="centre")
    sheet.text(WIDTH / 2, 71, f"GSTIN : {bill.seller_gstin}", size, align="centre")
    sheet.text(WIDTH / 2, 86, "TAX INVOICE", 10, bold=True, align="centre")
    sheet.line(MARGIN, 92, RIGHT, 92)
    date_text = day_text(bill.day, "%d-%m-%Y")
    place = state_text(bill.place, "{code}-{name}")
    left = [f"To: {bill.buyer.name}", *bill.buyer.address, f"GSTIN : {bill.buyer_gstin}"]
    right = [f"Inv No : {bill.number}", f"Date   : {date_text}", f"PO No  : {bill.po_number}",
             f"Supply : {place}"]  # fmt: skip
    for index, (a, b) in enumerate(zip(left, right, strict=True)):
        sheet.text(MARGIN, 106 + 13 * index, a, size)
        sheet.text(368, 106 + 13 * index, b, size)
    sheet.line(MARGIN, 152, RIGHT, 152)
    columns = [
        Column("No", 0.05), Column("Description", 0.48), Column("HSN", 0.09),
        Column("Qty", 0.08, "right"), Column("Unit", 0.08), Column("Price", 0.10, "right"),
        Column("Value", 0.12, "right"),
    ]  # fmt: skip
    edges = sheet.edges(columns, MARGIN, RIGHT)
    sheet.row(edges, columns, 164, [column.title for column in columns], size, bold=True)
    sheet.line(MARGIN, 170, RIGHT, 170)
    y = 184.0
    lines = []
    for number, line in enumerate(bill.lines, start=1):
        hsn = line.item.hsn[:4]
        values = [str(number), line.item.description, hsn, str(line.quantity), line.item.unit,
                  money(line.price, "plain"), money(line.value, "plain")]  # fmt: skip
        sheet.row(edges, columns, y, values, 8)
        lines.append(RawLine(description=values[1], hsn=hsn, quantity=values[3], unit=values[4],
                             unit_price=values[5], taxable_value=values[6],
                             gst_rate=percent(line.rate) if len(bill.tax_by_rate) > 1 else None))  # fmt: skip
        y += 11
        if len(bill.tax_by_rate) > 1:
            sheet.text(edges[1] + 4, y, f"GST {percent(line.rate)}", 8)
            y += 11
    sheet.line(MARGIN, y - 4, RIGHT, y - 4)
    tax = _tax_fields(bill, "plain", with_rates=True)
    rows = [("Sub Total", money(bill.taxable, "plain"))]
    for name in ("cgst", "sgst", "igst"):
        if f"{name}_amount" in tax:
            rate = tax.get(f"{name}_rate")
            rows.append((f"{name.upper()}{f' {rate}' if rate else ''}", tax[f"{name}_amount"]))
    if bill.round_off:
        rows.append(("Rounded Off", money(bill.round_off, "plain")))
    rows.append(("NET AMOUNT Rs", money(bill.total, "plain")))
    y += 10
    for label, value in rows:
        sheet.text(400, y, label, size, bold=label.startswith("NET"), align="left")
        sheet.text(RIGHT - 4, y, value, size, bold=label.startswith("NET"), align="right")
        y += 13
    y += 24
    for text in ["E.& O.E.  Goods once sold will not be taken back.", *note]:
        sheet.text(MARGIN, y, text, 8)
        y += 12
    sheet.text(RIGHT - 4, y + 30, f"For {bill.seller.name}", size, align="right")
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name.upper(), supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin, invoice_number=bill.number,
        invoice_date=date_text, po_number=bill.po_number, place_of_supply=place, lines=lines,
        taxable_total=money(bill.taxable, "plain"),
        round_off=money(bill.round_off, "plain") if bill.round_off else None,
        grand_total=money(bill.total, "plain"), **tax,
    )  # fmt: skip


def banner(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Development layout: labels above values, HSN first, rupee sign, totals on the left."""
    register_fonts()
    sheet = Sheet(rng, "Hind")
    shade = HexColor("#e9e4d8")
    sheet.fill(0, 0, WIDTH, 70, HexColor("#3b3f46"))
    white = Color(1, 1, 1)
    sheet.text(MARGIN, 34, bill.seller.name, 16, bold=True, color=white)
    sheet.text(MARGIN, 52, " · ".join(bill.seller.address), 8.5, color=white)
    date_text = day_text(bill.day, "%d %b %Y")
    place = state_text(bill.place, "{name}")
    meta = [("Tax Invoice #", bill.number), ("Issued on", date_text),
            ("Customer PO", bill.po_number), ("Place of Supply", place)]  # fmt: skip
    step = (RIGHT - MARGIN) / 4
    for index, (label, value) in enumerate(meta):
        sheet.text(MARGIN + step * index, 92, label, 8)
        sheet.text(MARGIN + step * index, 106, value, 9.5, bold=True)
    sheet.line(MARGIN, 116, RIGHT, 116)
    for x, title, party, gstin in ((MARGIN, "Seller", bill.seller, bill.seller_gstin),
                                   (310, "Customer", bill.buyer, bill.buyer_gstin)):  # fmt: skip
        sheet.text(x, 132, title, 8)
        sheet.text(x, 146, party.name, 10, bold=True)
        sheet.text(x, 159, party.address[0], 8.5)
        sheet.text(x, 171, party.address[1], 8.5)
        sheet.text(x, 184, f"GST No. {gstin}", 8.5)
    columns = [
        Column("HSN Code", 0.12), Column("Product", 0.38), Column("Quantity", 0.14, "right"),
        Column("Price/Unit", 0.13, "right"), Column("Tax %", 0.08, "right"),
        Column("Net Amount", 0.15, "right"),
    ]  # fmt: skip
    edges = sheet.edges(columns, MARGIN, RIGHT)
    sheet.fill(MARGIN, 202, RIGHT, 220, shade)
    sheet.row(edges, columns, 214, [column.title for column in columns], bold=True)
    y = 236.0
    lines = []
    for line in bill.lines:
        price, value, rate = money(line.price), money(line.value), percent(line.rate)
        sheet.row(edges, columns, y, [line.item.hsn, line.item.description,
                  f"{line.quantity} {line.item.unit}", f"₹{price}", rate, f"₹{value}"])  # fmt: skip
        lines.append(RawLine(description=line.item.description, hsn=line.item.hsn,
                             quantity=str(line.quantity), unit=line.item.unit, unit_price=price,
                             taxable_value=value, gst_rate=rate))  # fmt: skip
        y += 19
    sheet.line(MARGIN, y - 6, RIGHT, y - 6)
    tax = _tax_fields(bill, "indian", with_rates=False)
    rows = [("Value before tax", money(bill.taxable))]
    rows += [
        (name.upper(), tax[f"{name}_amount"])
        for name in ("cgst", "sgst", "igst")
        if f"{name}_amount" in tax
    ]
    if bill.round_off:
        rows.append(("Round off", money(bill.round_off)))
    rows.append(("Invoice Total", money(bill.total)))
    y += 12
    for label, value in rows:
        final = label == "Invoice Total"
        sheet.text(MARGIN + 4, y, label, 11 if final else 9, bold=final)
        sheet.text(
            MARGIN + 210,
            y,
            f"₹{value}" if final else value,
            11 if final else 9,
            bold=final,
            align="right",
        )
        y += 17
    y += 20
    for text in [*note, "Thank you for your business."]:
        sheet.text(MARGIN, y, text, 8)
        y += 12
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name, supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin, invoice_number=bill.number,
        invoice_date=date_text, po_number=bill.po_number, place_of_supply=place, lines=lines,
        taxable_total=money(bill.taxable),
        round_off=money(bill.round_off) if bill.round_off else None,
        grand_total=money(bill.total), **tax,
    )  # fmt: skip
