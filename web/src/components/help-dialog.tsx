"use client";

import type { Ref } from "react";
import { useShortcutSetting } from "@/lib/shortcuts";
import styles from "./help-dialog.module.css";

const GROUPS: { title: string; keys: [string, string][] }[] = [
  {
    title: "Invoice list",
    keys: [
      ["j", "Next invoice"],
      ["k", "Previous invoice"],
      ["Enter", "Open the invoice"],
      ["/", "Search"],
    ],
  },
  {
    title: "One invoice",
    keys: [
      ["j", "Next finding"],
      ["k", "Previous finding"],
      ["a", "Approve"],
      ["r", "Reject"],
      ["e", "Correct the fields"],
      ["n", "Next waiting invoice"],
      ["u", "Back to the list"],
    ],
  },
];

export function HelpDialog({ ref }: { ref: Ref<HTMLDialogElement> }) {
  const [enabled, setEnabled] = useShortcutSetting();
  return (
    <dialog ref={ref} className={styles.dialog} aria-labelledby="keys-title">
      <h2 id="keys-title">Keyboard shortcuts</h2>
      <div className={styles.groups}>
        {GROUPS.map((group) => (
          <section key={group.title}>
            <h3>{group.title}</h3>
            <dl>
              {group.keys.map(([key, meaning]) => (
                <div key={meaning}>
                  <dt>
                    <kbd>{key}</kbd>
                  </dt>
                  <dd>{meaning}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
      <label className={styles.setting}>
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)}
        />
        Use single-key shortcuts
      </label>
      <form method="dialog">
        <button className="button">Close</button>
      </form>
    </dialog>
  );
}
