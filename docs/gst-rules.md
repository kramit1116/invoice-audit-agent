# GST rules used, and where they come from

**This is not tax advice.** The project encodes a small set of GST rules for goods, enough to check
ordinary purchase invoices. Read the sources and ask a professional before acting on them.

Sources were read on 2026-12-14.

## Rates

**Status of the table.** `rates.json` was once lost (the old `.gitignore` rule `data/` excluded it) and
was rebuilt from memory for a few days. That version was wrong for headings 3208 (paints), 4802
(paper) and 8507 (accumulators), and it added 3209, 4819 and 8483 without a source. On 2026-12-14 the
table that was built from the official sources (listed below) was put back, and the three headings
with no official source were removed: the rules now answer "cannot check" for them, and no sample
item uses them. `tests/unit/test_rates.py` pins the three headings that were wrong. The table covers
only the headings the sample data uses; a heading that is not in it is never judged. `.gitignore` now
ignores only the top-level `/data/`.

`backend/src/invoice_audit/gst/data/rates.json` holds rates as dated data: each HSN heading has periods
with a start date, an end date and the allowed rates. Code never contains a rate.

| Period | Source |
|---|---|
| From 22 September 2025 | Notification 9/2025-Central Tax (Rate), 17 September 2025, read through the [consolidated chart of the West Bengal GST policy unit](https://comtax.wb.gov.in/GST/GST_PPU/CONSOLIDATED%20GST%20RATE%20CHART%20OF%20GOODS_20260416.pdf), as amended to 31 March 2026 |
| Up to 21 September 2025 | Annexures I and II of the [press release of the 56th GST Council meeting](https://gstcouncil.gov.in/sites/default/files/2025-09/press_release_press_information_bureau.pdf), 3 September 2025, which list each changed heading with its old and new rate |

Limits of this data:

- For headings that the annexures do not list, the rate before 22 September 2025 is taken to be the
  same as after it. That is an inference from "not listed as changed", not a separate reading of
  Notification 1/2017.
- The table covers only the headings used by the sample data, and only dates from 1 April 2025.
  Anything else produces "cannot check", never a pass or a fail.
- The chart was amended to 31 March 2026. Notification 1/2026-Central Tax (Rate) changed some entries
  from 1 May 2026; press reports describe beverages, which are not in this table. Later changes were
  not checked one by one.
- Some headings hold goods at more than one rate. For example heading 8504 is 18% but chargers for
  electric vehicles are 5%. The table lists both with the condition, and the check accepts either.

## Intra-state or inter-state

- Section 7(1) of the [IGST Act, 2017](https://www.mahagst.gov.in/public/uploads/mvatservices/1760513935IGST_Act.pdf):
  goods are an inter-state supply when the supplier's location and the place of supply are in
  different states or union territories. IGST applies.
- Section 8(1): in the same state or union territory it is an intra-state supply. CGST plus SGST (or
  UTGST) applies, half each.
- Section 10(1)(a): where goods move, the place of supply is where the movement ends for delivery.
- Section 10(1)(b): for "bill to, ship to", the place of supply is the principal place of business of
  the person who gave the direction.

The code compares the supplier's state (first two digits of the GSTIN) with the place of supply
printed on the invoice, and falls back to the buyer's state when none is printed. SEZ supplies are an
exception in section 8(1) and are not handled.

## Invoice contents

[Rule 46 of the CGST Rules](https://www.cggst.com/uploads/document/1755065070-rule-46.pdf): an invoice
needs a serial number "not exceeding sixteen characters" made of letters, digits, hyphen or slash and
"unique for a financial year", plus the HSN code, quantity, taxable value, rate and tax amount. This is
why the duplicate check compares number and financial year, and why a longer number is reported.

## Rounding

[Section 170 of the CGST Act](https://www.cggst.com/uploads/document/1752824769-section-170.pdf) rounds
tax to the nearest rupee, with fifty paise or more going up. Real invoices round per line, per tax or
only in the total, so the arithmetic checks allow a small tolerance and say so in the finding.

## GSTIN

Fifteen characters: state code (2), PAN (10), registration number in the state (1), `Z`, check
character. The check character uses a base-36 Luhn scheme. It is not described in the Act or the Rules;
the implementation is tested against the independent one in
[python-stdnum](https://arthurdejong.org/python-stdnum/doc/stdnum.in_.gstin). A correct check character
shows that the number is well formed, not that the registration exists.

## Made-up numbers in this repository

Every generated GSTIN has a PAN that starts with `ZZZ`, so it is well formed but plainly artificial.
All company names are fictional.
