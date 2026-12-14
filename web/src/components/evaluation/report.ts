import type { EvaluationReport } from "@/lib/api";

/** The parts of a results file that this page shows. The files come from `invoice-audit eval`. */
type ErrorResult = { expected: number; found: number; missed_silently: number };
type AuditNumbers = {
  invoices: number;
  clean_invoices: number;
  errors_expected: number;
  recall: number | null;
  precision: number | null;
  silent_misses: number;
  false_alarms_per_100_clean: number | null;
  money_at_risk_found_share: number | null;
  by_error: Record<string, ErrorResult>;
};
type ReadingNumbers = {
  invoices: number;
  fully_correct_invoices: number;
  line_items: { f1: number };
  fields: Record<string, { accuracy: number }>;
};
type Speed = { model_seconds: { median: number } | null; cost_usd_per_invoice?: number };

export type Report = {
  name: string;
  split: string;
  reader: string;
  title: string;
  run: { date: string; commit: string; model?: string; model_hardware?: string };
  audit: AuditNumbers;
  reading: ReadingNumbers;
  speed: Speed;
};

const READERS = ["rules", "local", "cascade", "claude", "perfect"];
const TITLES: Record<string, string> = {
  rules: "Rules only",
  local: "Local model",
  cascade: "Rules, then local model",
  claude: "Claude",
  perfect: "Perfect reading",
};

export function toReports(files: EvaluationReport[]): Report[] {
  return files
    .filter((file) => READERS.includes(file.reader))
    .map((file) => ({
      name: file.name,
      split: file.split,
      reader: file.reader,
      title: TITLES[file.reader] ?? file.reader,
      run: file.run as Report["run"],
      audit: (file.audit as { all: AuditNumbers }).all,
      reading: (file.reading as { all: ReadingNumbers }).all,
      speed: file.speed as Speed,
    }))
    .sort((a, b) => READERS.indexOf(a.reader) - READERS.indexOf(b.reader));
}

export const ERROR_NAMES: Record<string, string> = {
  "duplicate.exact": "Same invoice sent again",
  "duplicate.likely": "Same goods, altered number",
  "gstin.buyer_wrong": "Billed to another GSTIN",
  "gstin.supplier_invalid": "Supplier GSTIN not valid",
  "math.line": "Line does not multiply out",
  "math.total": "Total does not add up",
  "order.item_not_ordered": "Item not ordered",
  "order.not_found": "Order does not exist",
  "order.price_above": "Price above the order",
  "order.quantity_above": "More billed than ordered",
  "receipt.quantity_above": "More billed than received",
  "tax.amount_wrong": "Tax amount wrong",
  "tax.rate_wrong": "GST rate wrong for the date",
  "tax.type_wrong": "IGST and CGST/SGST mixed up",
};

export const percent = (share: number | null | undefined) =>
  share == null ? "–" : `${Math.round(share * 100)}%`;
