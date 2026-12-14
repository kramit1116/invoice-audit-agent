"use client";

import { fieldName } from "@/lib/format";
import { FieldValue, type FieldProps } from "./field-value";
import styles from "./fields-panel.module.css";

const GROUPS = [
  {
    title: "Parties",
    paths: ["supplier_name", "supplier_gstin", "buyer_name", "buyer_gstin"],
  },
  {
    title: "Reference",
    paths: ["invoice_number", "invoice_date", "po_number", "place_of_supply"],
  },
  {
    title: "Amounts",
    paths: [
      "taxable_total",
      "cgst_amount",
      "sgst_amount",
      "igst_amount",
      "round_off",
      "grand_total",
    ],
  },
];
const ONLY_WHEN_PRINTED = new Set(["cgst_amount", "sgst_amount", "igst_amount", "round_off"]);

export function FieldsPanel(props: FieldProps) {
  const { invoice, editing } = props;
  const isPrinted = (path: string) => invoice.extraction?.fields[path]?.status !== "missing";
  return (
    <section>
      <h2>What was read</h2>
      <div className={styles.groups}>
        {GROUPS.map((group) => (
          <dl key={group.title} aria-label={group.title}>
            {group.paths
              .filter((path) => editing || !ONLY_WHEN_PRINTED.has(path) || isPrinted(path))
              .map((path) => (
                <div key={path}>
                  <dt>{fieldName(path)}</dt>
                  <dd>
                    <FieldValue {...props} path={path} />
                  </dd>
                </div>
              ))}
          </dl>
        ))}
      </div>
    </section>
  );
}
