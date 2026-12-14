"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useDeferredValue, useRef, useState } from "react";
import { api, type InvoiceStatus } from "@/lib/api";
import { plural, rupees } from "@/lib/format";
import { useShortcuts } from "@/lib/shortcuts";
import { Empty, Failure, Loading } from "../states";
import { InvoiceTable } from "./invoice-table";
import styles from "./queue.module.css";
import { UploadArea } from "./upload";

type Tab = "waiting" | "working" | "decided" | "failed";
const TABS: { id: Tab; name: string; status: InvoiceStatus[]; empty: [string, string] }[] = [
  {
    id: "waiting",
    name: "Waiting for you",
    status: ["needs_review"],
    empty: ["Nothing is waiting", "New invoices appear here once they have been checked."],
  },
  {
    id: "working",
    name: "Being read",
    status: ["queued", "processing", "finalising"],
    empty: ["Nothing is being read", "Upload a PDF or a scan to start."],
  },
  {
    id: "decided",
    name: "Decided",
    status: ["approved", "rejected"],
    empty: ["No decisions yet", "Approved and rejected invoices are kept here."],
  },
  {
    id: "failed",
    name: "Failed",
    status: ["failed"],
    empty: ["Nothing has failed", "Files that could not be processed are listed here."],
  },
];

export function Queue() {
  const [tab, setTab] = useState<Tab>("waiting");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState(0);
  const searchBox = useRef<HTMLInputElement>(null);
  const router = useRouter();
  const current = TABS.find((item) => item.id === tab) ?? TABS[0]!;
  const words = useDeferredValue(search.trim());
  const sort = tab === "waiting" ? "risk" : "newest";
  const invoices = useQuery({
    queryKey: ["invoices", tab, words],
    queryFn: () => api.invoices({ status: current.status, search: words, sort }),
    placeholderData: keepPreviousData,
  });
  const rows = invoices.data?.items ?? [];
  const position = Math.min(selected, Math.max(rows.length - 1, 0));

  useShortcuts({
    j: () => setSelected(Math.min(position + 1, rows.length - 1)),
    k: () => setSelected(Math.max(position - 1, 0)),
    Enter: () => {
      const focused = document.activeElement;
      if (focused instanceof HTMLButtonElement || focused instanceof HTMLAnchorElement) {
        focused.click();
      } else if (rows[position]) router.push(`/invoices/${rows[position].id}`);
    },
    "/": () => searchBox.current?.focus(),
  });

  const counts = invoices.data?.counts ?? {};
  const waiting = counts.needs_review ?? 0;
  return (
    <UploadArea>
      {(uploadButton) => (
        <div className={styles.page}>
          <div className={styles.top}>
            <div>
              <h1>
                {rupees(invoices.data?.waiting_at_risk ?? 0, { paise: false })}{" "}
                <span className={styles.unit}>at risk</span>
              </h1>
              <p className="muted">in {plural(waiting, "invoice")} waiting for a decision</p>
            </div>
            {uploadButton}
          </div>

          <div className={styles.bar}>
            <div className={styles.tabs} role="group" aria-label="Show">
              {TABS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  aria-pressed={item.id === tab}
                  onClick={() => {
                    setTab(item.id);
                    setSelected(0);
                  }}
                >
                  {item.name}{" "}
                  <span className={styles.count}>
                    {item.status.reduce((sum, name) => sum + (counts[name] ?? 0), 0)}
                  </span>
                </button>
              ))}
            </div>
            <label className={styles.search}>
              <span className="hidden-label">Search by supplier, invoice number or file</span>
              <input
                ref={searchBox}
                className="field"
                type="search"
                placeholder="Supplier, number or file"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setSelected(0);
                }}
              />
            </label>
          </div>

          <div className={styles.sheet}>
            {invoices.isPending ? (
              <Loading label="Loading invoices" />
            ) : invoices.isError ? (
              <Failure error={invoices.error} retry={() => void invoices.refetch()} />
            ) : rows.length === 0 ? (
              words ? (
                <Empty title={`Nothing matches “${words}”`}>Try part of the name or number.</Empty>
              ) : (
                <Empty title={current.empty[0]}>{current.empty[1]}</Empty>
              )
            ) : (
              <InvoiceTable rows={rows} selected={position} showStatus={tab !== "waiting"} />
            )}
          </div>
          {invoices.data && invoices.data.total > rows.length && (
            <p className="muted">
              Showing the first {rows.length} of {invoices.data.total}. Search to narrow the list.
            </p>
          )}
        </div>
      )}
    </UploadArea>
  );
}
