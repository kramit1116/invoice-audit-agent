import type { Corrections, InvoiceDetail } from "@/lib/api";
import { rupees } from "@/lib/format";

/** Text typed by the reviewer, by field path, plus rows to leave out. */
export type Edits = { fields: Record<string, string>; removed: number[]; added: number };
export const NO_EDITS: Edits = { fields: {}, removed: [], added: 0 };

export const LINE_FIELDS = [
  "description",
  "hsn",
  "quantity",
  "unit",
  "unit_price",
  "gst_rate",
  "taxable_value",
] as const;

export function printedText(invoice: InvoiceDetail, path: string): string {
  return invoice.extraction?.fields[path]?.raw ?? "";
}

/** The text as read, or the repaired value when a note explains why it differs. */
export function shownText(invoice: InvoiceDetail, path: string): string {
  const raw = printedText(invoice, path);
  if (!invoice.extraction?.fields[path]?.note) return raw;
  const [part, index, name] = path.split(".");
  const { invoice: values } = invoice.extraction;
  if (part === "lines") {
    const line = values.lines[Number(index)];
    const paise = name === "unit_price" ? line?.unit_price_paise : line?.taxable_value;
    return paise == null ? raw : rupees(Number(paise), { paise: true });
  }
  const value = values[path as keyof typeof values];
  return typeof value === "number" ? rupees(value, { paise: true }) : String(value ?? raw);
}

export function changeField(edits: Edits, invoice: InvoiceDetail, path: string, text: string) {
  const fields = { ...edits.fields, [path]: text };
  if (text.trim() === printedText(invoice, path)) delete fields[path];
  return { ...edits, fields };
}

export function countEdits(edits: Edits): number {
  return Object.keys(edits.fields).length + edits.removed.length;
}

export function toCorrections(edits: Edits): Corrections {
  const fields = Object.entries(edits.fields).map(([path, text]) => [path, text.trim() || null]);
  return { fields: Object.fromEntries(fields), removed_lines: edits.removed };
}
