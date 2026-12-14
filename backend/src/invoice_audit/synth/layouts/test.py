"""Layouts for the test split. They were drawn after the readers were frozen.

Both use other words, another column order and other number styles than the development layouts.
"""

import random

from reportlab.lib.colors import HexColor

from invoice_audit.domain.invoice import RawInvoice, RawLine
from invoice_audit.synth.bill import Bill
from invoice_audit.synth.layouts.train import RIGHT, Printed, tax_fields
from invoice_audit.synth.printing import (
    MARGIN,
    WIDTH,
    Column,
    Sheet,
    day_text,
    money,
    percent,
    state_text,
)


def letterhead(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Centred serif letterhead, 'bill' wording and amounts in words."""
    sheet = Sheet(rng, "Times-Roman")
    ink = HexColor("#3a2c1a")
    sheet.text(WIDTH / 2, 50, bill.seller.name, 18, bold=True, align="centre", color=ink)
    sheet.text(WIDTH / 2, 65, ", ".join(bill.seller.address), 9.5, align="centre")
    sheet.text(WIDTH / 2, 78, f"GST Reg. {bill.seller_gstin}", 9.5, align="centre")
    sheet.line(MARGIN, 86, RIGHT, 86, 1.5)
    sheet.line(MARGIN, 89, RIGHT, 89, 0.5)
    date_text = day_text(bill.day, "%d.%m.%Y")
    sheet.text(MARGIN, 106, f"Bill No. {bill.number}", 10.5, bold=True)
    sheet.text(WIDTH / 2, 106, "GST BILL", 11, bold=True, align="centre")
    sheet.text(RIGHT, 106, f"Bill Date {date_text}", 10.5, bold=True, align="right")
    sheet.text(MARGIN, 128, f"M/s. {bill.buyer.name}", 10.5, bold=True)
    sheet.text(MARGIN, 141, ", ".join(bill.buyer.address), 9.5)
    place = state_text(bill.place, "{code} {name}")
    sheet.text(MARGIN, 154, f"Party GSTIN {bill.buyer_gstin}", 9.5)
    sheet.text(RIGHT, 154, f"Supply to State {place}", 9.5, align="right")
    sheet.text(
        MARGIN, 172, f"Against your order {bill.po_number} we have supplied the following.", 9.5
    )

    mixed = len(bill.tax_by_rate) > 1
    columns = [
        Column("S.No", 0.07, "centre"), Column("Particulars", 0.43), Column("HSN Code", 0.12),
        Column("Rate (Rs.)", 0.13, "right"), Column("Nos./Qty", 0.12, "right"),
        Column("Value (Rs.)", 0.13, "right"),
    ]  # fmt: skip
    edges = sheet.edges(columns, MARGIN, RIGHT)
    top = 184.0
    sheet.line(MARGIN, top, RIGHT, top)
    sheet.row(edges, columns, top + 13, [column.title for column in columns], 9, bold=True)
    sheet.line(MARGIN, top + 19, RIGHT, top + 19)
    y = top + 35
    lines = []
    for number, line in enumerate(bill.lines, start=1):
        price, value = money(line.price, "western"), money(line.value, "western")
        description = line.item.description
        sheet.row(edges, columns, y, [
            str(number), description, line.item.hsn, price, str(line.quantity), value,
        ], 9.5)  # fmt: skip
        if mixed:
            y += 12
            sheet.text(edges[1] + 4, y, f"taxable at {percent(line.rate)}", 8)
        lines.append(RawLine(
            description=description, hsn=line.item.hsn, quantity=str(line.quantity),
            unit_price=price, taxable_value=value,
            gst_rate=percent(line.rate) if mixed else None,
        ))  # fmt: skip
        y += 17
    bottom = max(y, 420)
    for edge in edges:
        sheet.line(edge, top, edge, bottom)
    sheet.line(MARGIN, bottom, RIGHT, bottom)

    tax = tax_fields(bill, "western", with_rates=True)
    names = {"cgst": "Add Central Tax", "sgst": "Add State Tax", "igst": "Add Integrated Tax"}
    rows = [("Goods value", money(bill.taxable, "western"))]
    for name, label in names.items():
        if f"{name}_amount" in tax:
            rate = tax.get(f"{name}_rate")
            rows.append((f"{label}{f' {rate}' if rate else ''}", tax[f"{name}_amount"]))
    if bill.round_off:
        rows.append(("Adjustment for paise", money(bill.round_off, "western")))
    y = bottom + 16
    for label, value in rows:
        sheet.text(RIGHT - 110, y, label, 9.5, align="right")
        sheet.text(RIGHT - 4, y, value, 9.5, align="right")
        y += 14
    sheet.line(RIGHT - 230, y - 8, RIGHT, y - 8)
    sheet.text(RIGHT - 110, y + 6, "Amount payable Rs.", 11, bold=True, align="right")
    sheet.text(RIGHT - 4, y + 6, money(bill.total, "western"), 11, bold=True, align="right")
    y += 34
    for text in ["Interest at 18% a year is charged on bills unpaid after 45 days.", *note]:
        sheet.text(MARGIN, y, text, 8.5)
        y += 12
    sheet.text(RIGHT, y + 40, f"For {bill.seller.name}", 9.5, align="right")
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name, supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin, invoice_number=bill.number,
        invoice_date=date_text, po_number=bill.po_number, place_of_supply=place, lines=lines,
        taxable_total=money(bill.taxable, "western"),
        round_off=money(bill.round_off, "western") if bill.round_off else None,
        grand_total=money(bill.total, "western"), **tax,
    )  # fmt: skip


def counterfoil(bill: Bill, rng: random.Random, note: list[str]) -> Printed:
    """Buyer first, totals at the top, seller in the footer, other column names."""
    sheet = Sheet(rng, "Helvetica")
    grey = HexColor("#666666")
    date_text = day_text(bill.day, "%b %d, %Y")
    sheet.text(MARGIN, 52, "Recipient", 8, color=grey)
    sheet.text(MARGIN, 66, bill.buyer.name, 11, bold=True)
    for index, part in enumerate(bill.buyer.address):
        sheet.text(MARGIN, 79 + 12 * index, part, 9)
    sheet.text(MARGIN, 103, f"Registration {bill.buyer_gstin}", 9)

    sheet.box(340, 38, RIGHT, 110)
    sheet.text(350, 54, "AMOUNT DUE", 8, color=grey)
    sheet.text(350, 76, f"Rs {money(bill.total)}", 17, bold=True)
    sheet.text(350, 98, "Payable by bank transfer", 8, color=grey)

    place = state_text(bill.place, "{name}")
    meta = [("Document", bill.number), ("Raised", date_text), ("Ref. order", bill.po_number),
            ("Destination state", place)]  # fmt: skip
    step = (RIGHT - MARGIN) / 4
    for index, (label, value) in enumerate(meta):
        sheet.text(MARGIN + step * index, 134, label, 8, color=grey)
        sheet.text(MARGIN + step * index, 147, value, 9.5, bold=True)

    columns = [
        Column("Material", 0.36), Column("Tax code", 0.11), Column("UoM", 0.07),
        Column("Billed", 0.08, "right"), Column("Basic", 0.12, "right"),
        Column("Assessable", 0.13, "right"),
Column("Levy %", 0.13, "right"),
    ]  # fmt: skip
    edges = sheet.edges(columns, MARGIN, RIGHT)
    sheet.line(MARGIN, 166, RIGHT, 166, 1)
    sheet.row(edges, columns, 178, [column.title for column in columns], 8, bold=True)
    sheet.line(MARGIN, 184, RIGHT, 184, 1)
    y = 199.0
    lines = []
    for line in bill.lines:
        rate = f"{line.rate.normalize():f}"
        price, value = money(line.price), money(line.value)
        hsn = line.item.hsn[:6]
        sheet.row(edges, columns, y, [
            line.item.description, hsn, line.item.unit, str(line.quantity), price, value,
            rate,
        ], 8.5)  # fmt: skip
        lines.append(RawLine(
            description=line.item.description, hsn=hsn, quantity=str(line.quantity),
            unit=line.item.unit, unit_price=price, taxable_value=value,
            gst_rate=rate,
        ))  # fmt: skip
        y += 17
    sheet.line(MARGIN, y - 8, RIGHT, y - 8, 1)
    tax = tax_fields(bill, "indian", with_rates=False)
    rows = [("Assessable value", money(bill.taxable))]
    rows += [
        (f"{name.upper()} amount", tax[f"{name}_amount"])
        for name in ("cgst", "sgst", "igst")
        if f"{name}_amount" in tax
    ]
    if bill.round_off:
        rows.append(("Paise adjusted", money(bill.round_off)))
    y += 8
    for label, value in rows:
        sheet.text(MARGIN + 4, y, label, 9)
        sheet.text(MARGIN + 230, y, value, 9, align="right")
        y += 14
    y += 20
    for text in [*note, "Subject to verification of quantity at the recipient's stores."]:
        sheet.text(MARGIN, y, text, 8)
        y += 12
    sheet.line(MARGIN, 770, RIGHT, 770)
    sheet.text(MARGIN, 784, f"Issued by {bill.seller.name}", 9, bold=True)
    sheet.text(MARGIN, 796, ", ".join(bill.seller.address), 8)
    sheet.text(RIGHT, 784, f"Registration {bill.seller_gstin}", 9, align="right")
    return sheet.finish(), RawInvoice(
        supplier_name=bill.seller.name, supplier_gstin=bill.seller_gstin,
        buyer_name=bill.buyer.name, buyer_gstin=bill.buyer_gstin, invoice_number=bill.number,
        invoice_date=date_text, po_number=bill.po_number, place_of_supply=place, lines=lines,
        taxable_total=money(bill.taxable),
        round_off=money(bill.round_off) if bill.round_off else None,
        grand_total=money(bill.total), **tax,
    )  # fmt: skip
