"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { type FormEvent, useRef } from "react";
import { api, ApiError, type NewUser } from "@/lib/api";
import { actionText, formatMoment, plural } from "@/lib/format";
import { Empty, Failure, Loading } from "../states";
import styles from "./administration.module.css";

export function Administration() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: Infinity });
  if (me.data && me.data.role !== "admin") {
    return <Empty title="For administrators">Your account can review invoices only.</Empty>;
  }
  return (
    <div className={styles.page}>
      <h1>Administration</h1>
      <FailedInvoices />
      <Accounts ownId={me.data?.id} />
      <AuditLog />
    </div>
  );
}

function FailedInvoices() {
  const queries = useQueryClient();
  const failed = useQuery({ queryKey: ["invoices", "failed-jobs"], queryFn: api.failed });
  const retry = useMutation({
    mutationFn: api.retry,
    onSettled: () => void queries.invalidateQueries({ queryKey: ["invoices"] }),
  });
  return (
    <section>
      <h2>Failed invoices</h2>
      <p className="muted">
        These were tried several times, or the file cannot be opened. They wait here until someone
        acts.
      </p>
      {failed.isPending ? (
        <Loading label="Loading failed invoices" />
      ) : failed.isError ? (
        <Failure error={failed.error} />
      ) : failed.data.length === 0 ? (
        <p className={styles.none}>Nothing has failed.</p>
      ) : (
        <ul className={styles.rows}>
          {failed.data.map((job) => (
            <li key={job.invoice_id}>
              <div>
                <Link href={`/invoices/${job.invoice_id}`}>{job.file_name}</Link>
                <p>{job.problem}</p>
                <p className="small muted">
                  {plural(job.attempts, "attempt")}
                  {job.failed_at && `, last ${formatMoment(job.failed_at)}`}
                </p>
              </div>
              <button
                type="button"
                className="button"
                disabled={retry.isPending}
                onClick={() => retry.mutate(job.invoice_id)}
              >
                Try again
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Accounts({ ownId }: { ownId?: string }) {
  const queries = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: api.users });
  const form = useRef<HTMLFormElement>(null);
  const refresh = () => {
    void queries.invalidateQueries({ queryKey: ["users"] });
    void queries.invalidateQueries({ queryKey: ["audit-log"] });
  };
  const add = useMutation({
    mutationFn: api.addUser,
    onSuccess: () => {
      form.current?.reset();
      refresh();
    },
  });
  const change = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => api.setUserActive(id, active),
    onSettled: refresh,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    add.mutate(Object.fromEntries(new FormData(event.currentTarget)) as NewUser);
  }

  return (
    <section>
      <h2>Accounts</h2>
      {users.isPending ? (
        <Loading label="Loading accounts" />
      ) : users.isError ? (
        <Failure error={users.error} />
      ) : (
        <ul className={styles.rows}>
          {users.data.map((user) => (
            <li key={user.id} data-off={!user.active || undefined}>
              <div>
                <strong>{user.name}</strong>
                <p className="muted">
                  {user.email}, {user.role}
                  {!user.active && ", switched off"}
                </p>
              </div>
              {user.id !== ownId && (
                <button
                  type="button"
                  className="button"
                  disabled={change.isPending}
                  onClick={() => change.mutate({ id: user.id, active: !user.active })}
                >
                  {user.active ? "Switch off" : "Switch on"}
                  <span className="hidden-label"> the account of {user.name}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <form ref={form} className={styles.form} onSubmit={submit}>
        <h3>Add an account</h3>
        <label>
          Name
          <input className="field" name="name" required maxLength={100} />
        </label>
        <label>
          Email
          <input className="field" name="email" type="email" required autoComplete="off" />
        </label>
        <label>
          Role
          <select className="field" name="role" defaultValue="reviewer">
            <option value="reviewer">Reviewer</option>
            <option value="admin">Administrator</option>
          </select>
        </label>
        <label>
          First password
          <input
            className="field"
            name="password"
            type="password"
            minLength={12}
            required
            autoComplete="new-password"
            aria-describedby="password-rule"
          />
          <span id="password-rule" className="small muted">
            At least 12 characters
          </span>
        </label>
        {add.error instanceof ApiError && (
          <p className="notice" data-tone="risk" role="alert">
            {add.error.message}
          </p>
        )}
        <button className="button primary" disabled={add.isPending}>
          Add account
        </button>
      </form>
    </section>
  );
}

function AuditLog() {
  const log = useInfiniteQuery({
    queryKey: ["audit-log"],
    queryFn: ({ pageParam }) => api.auditLog(pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => page.next_before ?? undefined,
  });
  return (
    <section>
      <h2>Audit log</h2>
      <p className="muted">Everything that was done, newest first. Entries cannot be changed.</p>
      {log.isPending ? (
        <Loading label="Loading the audit log" />
      ) : log.isError ? (
        <Failure error={log.error} />
      ) : (
        <>
          <ol className={styles.log}>
            {log.data.pages
              .flatMap((page) => page.items)
              .map((entry) => (
                <li key={entry.id}>
                  <time dateTime={entry.at}>{formatMoment(entry.at)}</time>
                  <span>
                    {entry.actor === "system" ? "The system" : entry.actor}{" "}
                    {actionText(entry.action)}
                    {typeof entry.details.email === "string" && ` (${entry.details.email})`}
                  </span>
                  {entry.invoice_id && <Link href={`/invoices/${entry.invoice_id}`}>Invoice</Link>}
                </li>
              ))}
          </ol>
          {log.hasNextPage && (
            <button
              type="button"
              className="button"
              disabled={log.isFetchingNextPage}
              onClick={() => void log.fetchNextPage()}
            >
              Show older entries
            </button>
          )}
        </>
      )}
    </section>
  );
}
