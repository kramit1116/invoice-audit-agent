import type { InvoiceStatus } from "@/lib/api";
import styles from "./status.module.css";

const NAMES: Record<InvoiceStatus, string> = {
  queued: "In line",
  processing: "Reading",
  needs_review: "Waiting",
  finalising: "Finishing",
  approved: "Approved",
  rejected: "Rejected",
  failed: "Failed",
};

export function Status({ value }: { value: InvoiceStatus }) {
  return (
    <span className={styles.status} data-status={value}>
      {NAMES[value]}
    </span>
  );
}
