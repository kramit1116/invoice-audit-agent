"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import type { InvoiceSummary } from "@/lib/api";
import { formatDate, formatMoment, plural, rupees } from "@/lib/format";
import { Status } from "../status";
import styles from "./invoice-table.module.css";

type Props = { rows: InvoiceSummary[]; selected: number; showStatus: boolean };

export function InvoiceTable({ rows, selected, showStatus }: Props) {
  const body = useRef<HTMLTableSectionElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    // Not on the first render: opening the list should not scroll it.
    if (moved.current) body.current?.rows[selected]?.scrollIntoView({ block: "nearest" });
    moved.current = true;
  }, [selected]);

  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th scope="col" className="number">
            At risk
          </th>
          <th scope="col">Supplier</th>
          <th scope="col">Findings</th>
          <th scope="col">Invoice date</th>
          <th scope="col" className="number">
            Total
          </th>
          <th scope="col">{showStatus ? "State" : "Received"}</th>
        </tr>
      </thead>
      <tbody ref={body}>
        {rows.map((row, index) => (
          <tr key={row.id} data-selected={index === selected || undefined}>
            <td className={styles.risk} data-none={row.at_risk === 0 || undefined}>
              {row.at_risk > 0 ? rupees(row.at_risk, { paise: false }) : "–"}
            </td>
            <td className={styles.supplier}>
              <Link href={`/invoices/${row.id}`}>{row.supplier_name ?? row.file_name}</Link>
              <span className="muted">{row.invoice_number ?? "Number not read yet"}</span>
            </td>
            <td className={styles.findings}>
              <Findings row={row} />
            </td>
            <td className={styles.date}>{row.invoice_date ? formatDate(row.invoice_date) : "–"}</td>
            <td className={styles.total}>
              {row.grand_total === null ? "–" : rupees(row.grand_total, { paise: false })}
            </td>
            <td className={styles.state}>
              {showStatus ? <Status value={row.status} /> : formatMoment(row.uploaded_at)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Findings({ row }: { row: InvoiceSummary }) {
  if (row.problem) return <span className={styles.problem}>{row.problem}</span>;
  if (["queued", "processing"].includes(row.status)) return <span className="muted">Not yet</span>;
  if (row.finding_count === 0) return <span className={styles.clear}>Nothing found</span>;
  return (
    <span className={styles.severity} data-severity={row.top_severity}>
      {row.headline}
      {row.finding_count > 1 && (
        <span className={styles.more}> and {plural(row.finding_count - 1, "more", "more")}</span>
      )}
    </span>
  );
}
