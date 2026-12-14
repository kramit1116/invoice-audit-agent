"use client";

import { useEffect, useRef } from "react";
import type { Finding, InvoiceDetail } from "@/lib/api";
import { fieldName, rupees } from "@/lib/format";
import styles from "./findings-list.module.css";

const SEVERITY = { high: "High", medium: "Medium", low: "Low" } as const;

type Props = {
  invoice: InvoiceDetail;
  selected: number | null;
  onSelect: (index: number) => void;
  onShowDocument: () => void;
};

export function FindingsList({ invoice, selected, onSelect, onShowDocument }: Props) {
  const list = useRef<HTMLOListElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (moved.current && selected !== null) {
      list.current?.children[selected]?.scrollIntoView({ block: "nearest" });
    }
    moved.current = true;
  }, [selected]);

  if (invoice.findings.length === 0) {
    return (
      <section>
        <h2>Nothing found</h2>
        <p className="muted">
          The sums, GST, order, receipts and earlier invoices all agree. It still needs your
          approval.
        </p>
      </section>
    );
  }
  return (
    <section>
      <h2>Findings</h2>
      <ol className={styles.list} ref={list}>
        {invoice.findings.map((finding, index) => (
          <li
            key={`${finding.code} ${finding.fields.join(" ")}`}
            className={styles.finding}
            data-severity={finding.severity}
            data-selected={index === selected || undefined}
          >
            <button type="button" aria-pressed={index === selected} onClick={() => onSelect(index)}>
              <span className={styles.title}>{finding.title}</span>
              {finding.amount_at_risk > 0 && (
                <span className={styles.amount}>{rupees(finding.amount_at_risk)}</span>
              )}
            </button>
            <p>{finding.detail}</p>
            <Evidence finding={finding} invoice={invoice} />
            {index === selected && finding.fields.length > 0 && (
              <button type="button" className={styles.show} onClick={onShowDocument}>
                Show on the document
              </button>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Evidence({ finding, invoice }: { finding: Finding; invoice: InvoiceDetail }) {
  const printed = finding.fields.flatMap((path) => {
    const info = invoice.extraction?.fields[path];
    return info?.raw ? [`${fieldName(path)} “${info.raw}”`] : [];
  });
  const sources = [...printed, ...finding.records.map((record) => record.label)];
  return (
    <p className={styles.evidence}>
      <span className={styles.severity}>{SEVERITY[finding.severity]}</span>
      {sources.length > 0 && <> from {sources.join(", ")}</>}
    </p>
  );
}
