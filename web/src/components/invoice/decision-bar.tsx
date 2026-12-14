"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, type InvoiceDetail } from "@/lib/api";
import { plural } from "@/lib/format";
import { countEdits, type Edits } from "./edits";
import styles from "./decision-bar.module.css";

export type Mode = "review" | "approve" | "reject" | "correct";
type Action = Exclude<Mode, "review">;

type Props = {
  invoice: InvoiceDetail;
  mode: Mode;
  edits: Edits;
  busy: boolean;
  error: unknown;
  onMode: (mode: Mode) => void;
  onCancel: () => void;
  onDecide: (action: Action, reason: string) => void;
};

export function DecisionBar({ invoice, mode, edits, busy, error, ...on }: Props) {
  return (
    <section className={styles.bar} aria-label="Your decision">
      {error instanceof ApiError && (
        <p className="notice" data-tone="risk" role="alert">
          {error.message}
        </p>
      )}
      {mode === "review" && (
        <div className={styles.buttons}>
          <button type="button" className="button primary" onClick={() => on.onMode("approve")}>
            Approve <kbd>a</kbd>
          </button>
          <button type="button" className="button danger" onClick={() => on.onMode("reject")}>
            Reject <kbd>r</kbd>
          </button>
          <button type="button" className="button" onClick={() => on.onMode("correct")}>
            Correct <kbd>e</kbd>
          </button>
        </div>
      )}
      {mode === "correct" && (
        <div className={styles.buttons}>
          <button
            type="button"
            className="button primary"
            disabled={busy || countEdits(edits) === 0}
            onClick={() => on.onDecide("correct", "")}
          >
            {countEdits(edits) === 0
              ? "Change a field to save"
              : `Save ${plural(countEdits(edits), "change")} and check again`}
          </button>
          <button type="button" className="button" onClick={on.onCancel}>
            Cancel
          </button>
        </div>
      )}
      {(mode === "approve" || mode === "reject") && (
        <ReasonForm key={mode} mode={mode} invoice={invoice} busy={busy} {...on} />
      )}
    </section>
  );
}

function ReasonForm({
  mode,
  invoice,
  busy,
  onCancel,
  onDecide,
}: Pick<Props, "invoice" | "busy" | "onCancel" | "onDecide"> & { mode: "approve" | "reject" }) {
  const [reason, setReason] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const required = mode === "reject" || invoice.top_severity === "high";
  useEffect(() => box.current?.focus(), []);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (!busy && (!required || reason.trim())) onDecide(mode, reason.trim());
  }

  const label =
    mode === "reject"
      ? "Why is it rejected?"
      : required
        ? "There is a high finding. Why can it be paid?"
        : "Note (optional)";
  return (
    <form className={styles.form} onSubmit={submit}>
      <label>
        {label}
        <textarea
          ref={box}
          className="field"
          rows={2}
          maxLength={2000}
          required={required}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") onCancel();
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) submit();
          }}
        />
      </label>
      <div className={styles.buttons}>
        <button className={`button ${mode === "approve" ? "primary" : "danger"}`} disabled={busy}>
          {mode === "approve" ? "Approve for payment" : "Reject invoice"}
        </button>
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
        <span className="small muted">Ctrl + Enter to confirm, Esc to cancel</span>
      </div>
    </form>
  );
}
