"use client";

import type { InvoiceDetail } from "@/lib/api";
import { fieldName } from "@/lib/format";
import { changeField, type Edits, printedText, shownText } from "./edits";
import styles from "./field-value.module.css";

export type FieldProps = {
  invoice: InvoiceDetail;
  editing: boolean;
  edits: Edits;
  badField: string | null;
  onEdit: (edits: Edits) => void;
  onSelect: (path: string) => void;
};

const DOUBT: Record<string, string> = {
  missing: "Not found",
  unsupported: "Not on the page",
  unreadable: "Not readable",
};

/** One value: text that can be traced to the page, or an input while correcting. */
export function FieldValue({
  path,
  invoice,
  editing,
  edits,
  badField,
  onEdit,
  onSelect,
  align,
}: FieldProps & { path: string; align?: "right" }) {
  const info = invoice.extraction?.fields[path];
  if (editing) {
    return (
      <input
        className={`field ${styles.input}`}
        data-align={align}
        aria-label={fieldName(path)}
        aria-invalid={badField === path || undefined}
        value={edits.fields[path] ?? printedText(invoice, path)}
        onChange={(event) => onEdit(changeField(edits, invoice, path, event.target.value))}
        onFocus={() => info?.source && onSelect(path)}
      />
    );
  }
  const doubt = info && DOUBT[info.status];
  const hint = [
    info?.status === "corrected" && "Corrected by a reviewer.",
    info?.note,
    doubt && info?.raw && `Read as “${info.raw}”.`,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <span className={styles.value} data-align={align}>
      {doubt ? (
        <span className={styles.doubt}>{doubt}</span>
      ) : info?.source ? (
        <button type="button" onClick={() => onSelect(path)} title="Show on the document">
          {shownText(invoice, path)}
        </button>
      ) : (
        <span>{info?.raw ?? "–"}</span>
      )}
      {hint && <span className={styles.hint}>{hint}</span>}
    </span>
  );
}
