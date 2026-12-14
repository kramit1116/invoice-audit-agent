"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, type DecisionRequest, type InvoiceDetail } from "@/lib/api";
import { formatDate, plural, rupees } from "@/lib/format";
import { useShortcuts } from "@/lib/shortcuts";
import { Failure, Loading } from "../states";
import { Status } from "../status";
import { DecisionBar, type Mode } from "./decision-bar";
import { DocumentView } from "./document-view";
import { type Edits, NO_EDITS, toCorrections } from "./edits";
import { FieldsPanel } from "./fields-panel";
import { FindingsList } from "./findings-list";
import { History } from "./history";
import styles from "./invoice-view.module.css";
import { LinesPanel } from "./lines-panel";
import { SupplierNote } from "./supplier-note";

const BUSY = ["queued", "processing", "finalising"];

export function InvoiceView({ id }: { id: string }) {
  const invoice = useQuery({
    queryKey: ["invoice", id],
    queryFn: () => api.invoice(id),
    // Live events do this already; this covers a lost connection while the invoice is being read.
    refetchInterval: (query) => (BUSY.includes(query.state.data?.status ?? "") ? 4000 : false),
  });
  if (invoice.isPending) return <Loading label="Loading the invoice" />;
  if (invoice.isError) {
    return <Failure error={invoice.error} retry={() => void invoice.refetch()} />;
  }
  // A new revision starts with a clean form.
  return <Workspace key={invoice.data.revision} invoice={invoice.data} />;
}

function Workspace({ invoice }: { invoice: InvoiceDetail }) {
  const router = useRouter();
  const queries = useQueryClient();
  const [mode, setMode] = useState<Mode>("review");
  const [edits, setEdits] = useState<Edits>(NO_EDITS);
  const [finding, setFinding] = useState(0);
  const [field, setField] = useState<string | null>(null);
  const [side, setSide] = useState<"audit" | "document">("audit");
  const open = invoice.status === "needs_review";
  const correcting = open && mode === "correct";

  const decide = useMutation({
    mutationFn: (body: DecisionRequest) => api.decide(invoice.id, body),
    onSuccess: () => {
      setMode("review");
      setEdits(NO_EDITS);
    },
    onSettled: () => {
      void queries.invalidateQueries({ queryKey: ["invoice", invoice.id] });
      void queries.invalidateQueries({ queryKey: ["invoices"] });
    },
  });
  const badField =
    decide.error instanceof ApiError && decide.error.code === "bad_value"
      ? decide.error.field
      : null;

  const goTo = (path: string) => router.push(path);
  const change = (next: Mode) => {
    if (!open) return;
    decide.reset();
    setMode(next);
  };
  const choose = (index: number) => {
    setField(null);
    setFinding(Math.max(0, Math.min(index, invoice.findings.length - 1)));
  };
  useShortcuts({
    j: () => choose(finding + 1),
    k: () => choose(finding - 1),
    a: () => change("approve"),
    r: () => change("reject"),
    e: () => change("correct"),
    n: () => invoice.next_waiting && goTo(`/invoices/${invoice.next_waiting}`),
    u: () => goTo("/queue"),
  });

  const highlighted = field ? [field] : (invoice.findings[finding]?.fields ?? []);
  return (
    <div className={styles.view}>
      <title>{`${invoice.invoice_number ?? invoice.file_name} · Invoice audit`}</title>
      <Summary invoice={invoice} />
      <div className={styles.switch} role="group" aria-label="Show">
        <button type="button" aria-pressed={side === "audit"} onClick={() => setSide("audit")}>
          Audit
        </button>
        <button
          type="button"
          aria-pressed={side === "document"}
          onClick={() => setSide("document")}
        >
          Document
        </button>
      </div>
      <div className={styles.columns} data-side={side}>
        <DocumentView invoice={invoice} highlighted={highlighted} />
        <div className={styles.audit}>
          {invoice.problem && (
            <p className="notice" data-tone="risk">
              {invoice.problem}
            </p>
          )}
          {invoice.extraction?.notes.map((note) => (
            <p key={note} className="notice">
              {note}
            </p>
          ))}
          {BUSY.includes(invoice.status) && invoice.status !== "finalising" ? (
            <Loading label="This invoice is being read and checked. It opens by itself when ready." />
          ) : (
            <>
              <FindingsList
                invoice={invoice}
                selected={field ? null : finding}
                onSelect={choose}
                onShowDocument={() => setSide("document")}
              />
              {invoice.extraction && (
                <>
                  <LinesPanel
                    invoice={invoice}
                    editing={correcting}
                    edits={edits}
                    badField={badField}
                    onEdit={setEdits}
                    onSelect={setField}
                  />
                  <FieldsPanel
                    invoice={invoice}
                    editing={correcting}
                    edits={edits}
                    badField={badField}
                    onEdit={setEdits}
                    onSelect={setField}
                  />
                </>
              )}
              {invoice.note && (
                <SupplierNote text={invoice.note} author={invoice.note_author ?? "template"} />
              )}
            </>
          )}
          <History entries={invoice.history} />
        </div>
      </div>
      {open && (
        <DecisionBar
          invoice={invoice}
          mode={mode}
          edits={edits}
          busy={decide.isPending}
          error={decide.error}
          onMode={change}
          onCancel={() => {
            change("review");
            setEdits(NO_EDITS);
          }}
          onDecide={(action, reason) =>
            decide.mutate({
              action,
              reason: reason || null,
              expected_version: invoice.version,
              corrections: action === "correct" ? toCorrections(edits) : null,
            })
          }
        />
      )}
      {!open && invoice.next_waiting && (
        <p className={styles.next}>
          <Link className="button primary" href={`/invoices/${invoice.next_waiting}`}>
            Next waiting invoice <kbd>n</kbd>
          </Link>
        </p>
      )}
    </div>
  );
}

function Summary({ invoice }: { invoice: InvoiceDetail }) {
  const clean = invoice.findings.length === 0;
  return (
    <header className={styles.summary}>
      <div>
        <p className="small">
          <Link href="/queue">All invoices</Link>
        </p>
        <h1>{invoice.supplier_name ?? invoice.file_name}</h1>
        <p className="muted">
          {invoice.invoice_number ?? "Number not read"}
          {invoice.invoice_date && `, ${formatDate(invoice.invoice_date)}`}
        </p>
      </div>
      <dl className={styles.figures}>
        <div>
          <dt>State</dt>
          <dd>
            <Status value={invoice.status} />
          </dd>
        </div>
        <div>
          <dt>Invoice total</dt>
          <dd>{invoice.grand_total === null ? "–" : rupees(invoice.grand_total)}</dd>
        </div>
        <div data-risk={invoice.at_risk > 0 || undefined}>
          <dt>At risk</dt>
          <dd>{rupees(invoice.at_risk)}</dd>
        </div>
        <div>
          <dt>Findings</dt>
          <dd>{clean ? "None" : plural(invoice.findings.length, "finding")}</dd>
        </div>
      </dl>
    </header>
  );
}
