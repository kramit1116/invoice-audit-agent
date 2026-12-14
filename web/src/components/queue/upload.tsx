"use client";

import { useQueryClient } from "@tanstack/react-query";
import { type DragEvent, type ReactNode, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { plural } from "@/lib/format";
import styles from "./upload.module.css";

const TYPES = "application/pdf,image/png,image/jpeg";
type Result = { added: number; known: number; refused: { name: string; reason: string }[] };

/** The whole page takes dropped files; the button does the same for mouse and keyboard. */
export function UploadArea({ children }: { children: (button: ReactNode) => ReactNode }) {
  const queries = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const depth = useRef(0);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(0);
  const [result, setResult] = useState<Result | null>(null);

  async function send(files: File[]) {
    if (files.length === 0) return;
    setBusy(files.length);
    setResult(null);
    const next: Result = { added: 0, known: 0, refused: [] };
    for (const file of files) {
      try {
        const answer = await api.upload(file);
        if (answer.is_new) next.added += 1;
        else next.known += 1;
      } catch (error) {
        const reason = error instanceof ApiError ? error.message : "It could not be sent.";
        next.refused.push({ name: file.name, reason });
      }
    }
    setBusy(0);
    setResult(next);
    if (input.current) input.current.value = "";
    void queries.invalidateQueries({ queryKey: ["invoices"] });
  }

  const enter = (event: DragEvent) => {
    if (!event.dataTransfer.types.includes("Files")) return;
    depth.current += 1;
    setOver(true);
  };
  const leave = () => {
    depth.current = Math.max(0, depth.current - 1);
    if (depth.current === 0) setOver(false);
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    depth.current = 0;
    setOver(false);
    void send([...event.dataTransfer.files]);
  };

  const button = (
    <div className={styles.control}>
      <input
        ref={input}
        id="upload"
        className={styles.input}
        type="file"
        multiple
        accept={TYPES}
        disabled={busy > 0}
        onChange={(event) => void send([...(event.target.files ?? [])])}
      />
      <label htmlFor="upload" className="button primary">
        {busy > 0 ? `Sending ${plural(busy, "file")}` : "Upload invoices"}
      </label>
      <p className="small muted">PDF, PNG or JPEG, up to 10 MB. You can also drop files here.</p>
    </div>
  );

  return (
    <div
      className={styles.area}
      data-over={over || undefined}
      onDragEnter={enter}
      onDragLeave={leave}
      onDragOver={(event) => event.preventDefault()}
      onDrop={drop}
    >
      <div role="status">{result && <Summary result={result} />}</div>
      {children(button)}
    </div>
  );
}

function Summary({ result }: { result: Result }) {
  const { added, known, refused } = result;
  return (
    <div className={`notice ${styles.result}`} data-tone={refused.length ? "risk" : undefined}>
      {added > 0 && <p>{plural(added, "file")} received. Reading starts now.</p>}
      {known > 0 && <p>{plural(known, "file was", "files were")} already here.</p>}
      {refused.map((file) => (
        <p key={file.name}>
          <strong>{file.name}</strong>: {file.reason}
        </p>
      ))}
    </div>
  );
}
