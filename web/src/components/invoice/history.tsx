import type { HistoryEntry } from "@/lib/api";
import { actionText, formatMoment } from "@/lib/format";
import styles from "./history.module.css";

export function History({ entries }: { entries: HistoryEntry[] }) {
  return (
    <section>
      <h2>History</h2>
      <ol className={styles.list}>
        {entries.map((entry, index) => {
          const reason = entry.details.reason;
          return (
            <li key={index}>
              <time dateTime={entry.at}>{formatMoment(entry.at)}</time>
              <span>
                <strong>{entry.actor === "system" ? "The system" : entry.actor}</strong>{" "}
                {actionText(entry.action)}
                {typeof reason === "string" && <q>{reason}</q>}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
