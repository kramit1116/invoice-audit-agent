"use client";

import { useState } from "react";
import styles from "./supplier-note.module.css";

export function SupplierNote({ text, author }: { text: string; author: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }
  return (
    <section>
      <h2>Draft message to the supplier</h2>
      <p className="muted">
        {author === "template" ? "Written from the findings." : `Reworded by ${author}.`} Nothing is
        sent from here.
      </p>
      <blockquote className={styles.note}>{text}</blockquote>
      <button type="button" className="button" onClick={() => void copy()}>
        <span role="status">{copied ? "Copied" : "Copy the message"}</span>
      </button>
    </section>
  );
}
