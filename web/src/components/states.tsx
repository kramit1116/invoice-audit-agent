"use client";

import { ApiError } from "@/lib/api";
import styles from "./states.module.css";

export function Loading({ label }: { label: string }) {
  return (
    <p className={styles.state} role="status">
      {label}
    </p>
  );
}

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  const message =
    error instanceof ApiError ? error.message : "Something went wrong while loading this.";
  return (
    <div className={styles.state} role="alert">
      <p>{message}</p>
      {retry && (
        <button type="button" className="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className={styles.state}>
      <h2>{title}</h2>
      {children && <p className="muted">{children}</p>}
    </div>
  );
}
