"use client";

import type { InvoiceDetail } from "@/lib/api";
import { fieldName, rupees } from "@/lib/format";
import { LINE_FIELDS } from "./edits";
import { FieldValue, type FieldProps } from "./field-value";
import styles from "./lines-panel.module.css";

/** Three-way comparison: what was billed, ordered and received, side by side. */
export function LinesPanel(props: FieldProps) {
  const { invoice, editing } = props;
  const { order } = invoice;
  return (
    <section>
      <h2>Lines</h2>
      <p className="muted">
        {order
          ? `Compared with order ${order.number}${receiptText(invoice)}`
          : "There is no order to compare with."}
      </p>
      {editing ? <LineEditor {...props} /> : <LineTable {...props} />}
    </section>
  );
}

function receiptText({ receipts }: InvoiceDetail): string {
  if (receipts.length === 0) return ". No goods receipt is on record.";
  return ` and ${receipts.length === 1 ? "receipt" : "receipts"} ${receipts
    .map((receipt) => receipt.number)
    .join(", ")}.`;
}

function received(invoice: InvoiceDetail, orderLine: number): number {
  return invoice.receipts
    .flatMap((receipt) => receipt.lines)
    .filter((line) => line.order_line_no === orderLine)
    .reduce((sum, line) => sum + Number(line.quantity_accepted), 0);
}

function LineTable(props: FieldProps) {
  const { invoice } = props;
  const lines = invoice.extraction?.invoice.lines ?? [];
  if (lines.length === 0) {
    return <p className="notice">No rows were read. Use “Correct” to type them in.</p>;
  }
  const flagged = new Set(invoice.findings.flatMap((finding) => finding.fields));
  return (
    <div className={styles.scroll} tabIndex={0} role="group" aria-label="Lines, scrolls sideways">
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col" className="number">
              Billed
            </th>
            <th scope="col" className="number">
              Ordered
            </th>
            <th scope="col" className="number">
              Received
            </th>
            <th scope="col" className="number">
              Price
            </th>
            <th scope="col" className="number">
              Order price
            </th>
            <th scope="col" className="number">
              Value
            </th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => {
            const match = invoice.order?.lines.find(
              (item) => item.line_no === invoice.line_matches[index],
            );
            const at = (name: string) => `lines.${index}.${name}`;
            const flag = (name: string) => flagged.has(at(name)) || undefined;
            return (
              <tr key={index}>
                <th scope="row">
                  <FieldValue {...props} path={at("description")} />
                  <span className={styles.hsn}>
                    HSN {line.hsn ?? "not read"}
                    {line.gst_rate !== null && `, GST ${Number(line.gst_rate)}%`}
                  </span>
                </th>
                <td className="number" data-flag={flag("quantity")}>
                  <FieldValue {...props} path={at("quantity")} align="right" />
                </td>
                <td className="number">{match ? Number(match.quantity) : "–"}</td>
                <td className="number">{match ? received(invoice, match.line_no) : "–"}</td>
                <td className="number" data-flag={flag("unit_price")}>
                  <FieldValue {...props} path={at("unit_price")} align="right" />
                </td>
                <td className="number">
                  {match ? rupees(Number(match.unit_price_paise), { paise: true }) : "–"}
                </td>
                <td className="number" data-flag={flag("taxable_value")}>
                  <FieldValue {...props} path={at("taxable_value")} align="right" />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function LineEditor(props: FieldProps) {
  const { invoice, edits, onEdit } = props;
  const existing = invoice.extraction?.invoice.lines.length ?? 0;
  const toggle = (index: number) => {
    const removed = edits.removed.includes(index)
      ? edits.removed.filter((item) => item !== index)
      : [...edits.removed, index];
    onEdit({ ...edits, removed });
  };
  return (
    <div className={styles.editor}>
      {Array.from({ length: existing + edits.added }, (_, index) => {
        const gone = edits.removed.includes(index);
        return (
          <div key={index} className={styles.line}>
            <fieldset disabled={gone}>
              <legend>Line {index + 1}</legend>
              <div className={styles.inputs}>
                {LINE_FIELDS.map((name) => (
                  <label key={name} data-wide={name === "description" || undefined}>
                    <span aria-hidden="true">{fieldName(name)}</span>
                    <FieldValue {...props} path={`lines.${index}.${name}`} />
                  </label>
                ))}
              </div>
            </fieldset>
            {index < existing && (
              <button type="button" className={styles.remove} onClick={() => toggle(index)}>
                {gone ? "Keep" : "Remove"}
                <span className="hidden-label"> line {index + 1}</span>
              </button>
            )}
          </div>
        );
      })}
      <button
        type="button"
        className="button"
        onClick={() => onEdit({ ...edits, added: edits.added + 1 })}
      >
        Add a line
      </button>
    </div>
  );
}
