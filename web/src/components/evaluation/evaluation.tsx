"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/lib/api";
import { fieldName } from "@/lib/format";
import { Empty, Failure, Loading } from "../states";
import styles from "./evaluation.module.css";
import { ERROR_NAMES, percent, type Report, toReports } from "./report";

const SPLITS = [
  { id: "test", name: "Test", about: "two layouts that were drawn after the readers were frozen" },
  { id: "dev", name: "Development", about: "the layout used for tuning, so these are flattering" },
];

export function Evaluation() {
  const files = useQuery({ queryKey: ["evaluation"], queryFn: api.evaluation });
  const [split, setSplit] = useState("test");
  if (files.isPending) return <Loading label="Loading results" />;
  if (files.isError) return <Failure error={files.error} retry={() => void files.refetch()} />;
  const all = toReports(files.data);
  const reports = all.filter((report) => report.split === split);
  const chosen = SPLITS.find((item) => item.id === split)!;
  if (all.length === 0) {
    return (
      <Empty title="No results yet">Run “invoice-audit eval” to write some to results/.</Empty>
    );
  }
  return (
    <div className={styles.page}>
      <div className={styles.intro}>
        <h1>How well does it read and check?</h1>
        <p>
          Measured on synthetic invoices with errors put in on purpose. Nothing here comes from real
          companies, and real paper will be harder. “Perfect reading” shows what the checks do when
          no value is misread.
        </p>
        <div className={styles.splits} role="group" aria-label="Data set">
          {SPLITS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={item.id === split}
              onClick={() => setSplit(item.id)}
            >
              {item.name}
            </button>
          ))}
        </div>
        {reports[0] && (
          <p className="muted">
            {reports[0].audit.invoices} invoices, {reports[0].audit.clean_invoices} without errors,
            from {chosen.about}.
          </p>
        )}
      </div>
      {reports.length === 0 ? (
        <Empty title="No results for this data set" />
      ) : (
        <>
          <Overview reports={reports} />
          <Breakdown
            title="Errors found, by type"
            note="Found out of all that were put in. A miss is silent when the reviewer is not even asked to look."
            reports={reports}
            rows={rowNames(reports, (report) => report.audit.by_error, ERROR_NAMES)}
            cell={(report, key) => {
              const result = report.audit.by_error[key];
              if (!result || result.expected === 0) return null;
              const silent = result.missed_silently;
              return {
                share: result.found / result.expected,
                text: `${result.found} of ${result.expected}`,
                extra: silent > 0 ? `${silent} silent` : undefined,
              };
            }}
          />
          <Breakdown
            title="Fields read correctly"
            note="Share of invoices where the value equals the printed one exactly."
            reports={reports.filter((report) => report.reader !== "perfect")}
            rows={rowNames(reports, (report) => report.reading.fields)}
            cell={(report, key) => {
              const result = report.reading.fields[key];
              return result ? { share: result.accuracy, text: percent(result.accuracy) } : null;
            }}
          />
          <Runs reports={reports} />
        </>
      )}
    </div>
  );
}

function rowNames(
  reports: Report[],
  pick: (report: Report) => Record<string, unknown>,
  names?: Record<string, string>,
): [string, string][] {
  const keys = [...new Set(reports.flatMap((report) => Object.keys(pick(report))))];
  return keys
    .filter((key) => !names || key in names)
    .map((key): [string, string] => [key, names?.[key] ?? nameOfField(key)])
    .sort(([, a], [, b]) => a.localeCompare(b));
}

const nameOfField = (key: string) =>
  key.startsWith("line.") ? `${fieldName(key.slice(5))} (line)` : fieldName(key);

const MEASURES: { name: string; about: string; value: (report: Report) => string }[] = [
  {
    name: "Errors found",
    about: "recall",
    value: ({ audit }) => percent(audit.recall),
  },
  {
    name: "Findings that are right",
    about: "precision",
    value: ({ audit }) => percent(audit.precision),
  },
  {
    name: "False alarms",
    about: "per 100 clean invoices",
    value: ({ audit }) => String(audit.false_alarms_per_100_clean ?? "–"),
  },
  {
    name: "Silent misses",
    about: "errors nobody is told about",
    value: ({ audit }) => `${audit.silent_misses} of ${audit.errors_expected}`,
  },
  {
    name: "Money at risk found",
    about: "share of rupees",
    value: ({ audit }) => percent(audit.money_at_risk_found_share),
  },
  {
    name: "Read without a mistake",
    about: "whole invoices",
    value: ({ reading }) => `${reading.fully_correct_invoices} of ${reading.invoices}`,
  },
  {
    name: "Line items",
    about: "F1",
    value: ({ reading }) => reading.line_items.f1.toFixed(2),
  },
  {
    name: "Model time",
    about: "median seconds, when used",
    value: ({ speed }) => speed.model_seconds?.median.toFixed(1) ?? "none",
  },
  {
    name: "Model cost",
    about: "US dollars per invoice",
    value: ({ speed }) => speed.cost_usd_per_invoice?.toFixed(4) ?? "none",
  },
];

function Overview({ reports }: { reports: Report[] }) {
  return (
    <div className={styles.scroll} tabIndex={0} role="group" aria-label="Readers compared">
      <table className={styles.table}>
        <thead>
          <tr>
            <td />
            {reports.map((report) => (
              <th key={report.name} scope="col">
                {report.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {MEASURES.map((measure) => (
            <tr key={measure.name}>
              <th scope="row">
                {measure.name} <span className="muted">{measure.about}</span>
              </th>
              {reports.map((report) => (
                <td key={report.name} className={styles.figure}>
                  {measure.value(report)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Cell = { share: number; text: string; extra?: string } | null;

/** One bar per cell, always from zero to the full width, so columns can be compared. */
function Breakdown({
  title,
  note,
  reports,
  rows,
  cell,
}: {
  title: string;
  note: string;
  reports: Report[];
  rows: [string, string][];
  cell: (report: Report, key: string) => Cell;
}) {
  return (
    <section>
      <h2>{title}</h2>
      <p className="muted">{note}</p>
      <div className={styles.scroll} tabIndex={0} role="group" aria-label={title}>
        <table className={styles.table}>
          <thead>
            <tr>
              <td />
              {reports.map((report) => (
                <th key={report.name} scope="col">
                  {report.title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([key, name]) => (
              <tr key={key}>
                <th scope="row">{name}</th>
                {reports.map((report) => {
                  const value = cell(report, key);
                  return (
                    <td key={report.name}>
                      {value ? (
                        <>
                          <span className={styles.value}>
                            {value.text}
                            {value.extra && <span className={styles.extra}>{value.extra}</span>}
                          </span>
                          <span className={styles.track} aria-hidden="true">
                            <span style={{ width: `${value.share * 100}%` }} />
                          </span>
                        </>
                      ) : (
                        "–"
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Runs({ reports }: { reports: Report[] }) {
  return (
    <section>
      <h2>Where the numbers come from</h2>
      <ul className={styles.runs}>
        {reports.map((report) => (
          <li key={report.name}>
            <strong>{report.title}</strong>: results/{report.name}.json, {report.run.date}, commit{" "}
            {report.run.commit}
            {report.run.model && `, ${report.run.model}`}
            {report.run.model_hardware && ` on ${report.run.model_hardware}`}
          </li>
        ))}
      </ul>
    </section>
  );
}
