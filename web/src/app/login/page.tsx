"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useState } from "react";
import { api, ApiError } from "@/lib/api";
import styles from "./login.module.css";

/** Only paths inside this site, so that a link cannot send someone elsewhere after signing in. */
function safePath(next: string | null): string {
  return next && /^\/[a-z]/.test(next) ? next : "/queue";
}

function LoginForm() {
  const router = useRouter();
  const queries = useQueryClient();
  const next = safePath(useSearchParams().get("next"));
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setProblem(null);
    try {
      const me = await api.login(String(form.get("email")), String(form.get("password")));
      queries.clear();
      queries.setQueryData(["me"], me);
      router.replace(next);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Signing in did not work.");
      setBusy(false);
    }
  }

  return (
    <form className={styles.form} onSubmit={submit}>
      <label>
        Email
        <input className="field" name="email" type="email" autoComplete="username" required />
      </label>
      <label>
        Password
        <input
          className="field"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />
      </label>
      {problem && (
        <p className="notice" data-tone="risk" role="alert">
          {problem}
        </p>
      )}
      <button className="button primary" disabled={busy}>
        {busy ? "Signing in" : "Sign in"}
      </button>
    </form>
  );
}

export default function LoginPage() {
  return (
    <main className={styles.page}>
      <title>Sign in · Invoice audit</title>
      <div className={styles.sheet}>
        <h1>Invoice audit</h1>
        <p className="muted">
          Supplier invoices, checked against orders, goods receipts and GST rules before anyone
          pays.
        </p>
        <Suspense>
          <LoginForm />
        </Suspense>
      </div>
    </main>
  );
}
