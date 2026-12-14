"use client";

import { useEffect, useRef, useState } from "react";
import { type InvoiceDetail, originalFile, pageImage } from "@/lib/api";
import { fieldName } from "@/lib/format";
import styles from "./document-view.module.css";

type Props = { invoice: InvoiceDetail; highlighted: string[] };
const ZOOMS = [100, 140, 190];

/** The page as the reader saw it, with the words behind the selected finding marked. */
export function DocumentView({ invoice, highlighted }: Props) {
  const [zoom, setZoom] = useState(0);
  const frame = useRef<HTMLDivElement>(null);
  const wanted = highlighted.join(" ");

  useEffect(() => {
    const mark = frame.current?.querySelector<HTMLElement>("mark");
    if (!mark || !frame.current) return;
    const area = frame.current.getBoundingClientRect();
    const place = mark.getBoundingClientRect();
    if (place.top < area.top + 40 || place.bottom > area.bottom - 40) {
      frame.current.scrollBy({ top: place.top - area.top - area.height / 3, behavior: "smooth" });
    }
  }, [wanted]);

  const marks = highlighted.flatMap((path) => {
    const source = invoice.extraction?.fields[path]?.source;
    return source ? [{ path, ...source }] : [];
  });

  return (
    <section className={styles.document} aria-label="Document">
      <div className={styles.tools}>
        <p className="small muted">
          {invoice.pages.some((page) => page.source === "ocr")
            ? "Scan, straightened and read with OCR"
            : invoice.pages.length > 0 && "Digital document"}
        </p>
        <div>
          <button
            type="button"
            onClick={() => setZoom((zoom + 1) % ZOOMS.length)}
            aria-label={`Zoom, now ${ZOOMS[zoom]} percent`}
          >
            {ZOOMS[zoom]}%
          </button>
          <a href={originalFile(invoice.id)} download>
            Original file
          </a>
        </div>
      </div>
      <div className={styles.frame} ref={frame} tabIndex={0} role="group" aria-label="Pages">
        {invoice.pages.length === 0 && <p className={styles.none}>No page to show.</p>}
        {invoice.pages.map((page) => (
          <figure key={page.number} className={styles.page} style={{ width: `${ZOOMS[zoom]}%` }}>
            {/* A plain img: the picture is private, so it must not go through an image service. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={pageImage(invoice.id, page.number)}
              alt={`Page ${page.number} of ${invoice.file_name}`}
              width={Math.round(page.width)}
              height={Math.round(page.height)}
            />
            {marks
              .filter((mark) => mark.page === page.number)
              .map(({ path, box, text }) => (
                <mark
                  key={path}
                  className={styles.mark}
                  style={{
                    left: `${box[0] * 100}%`,
                    top: `${box[1] * 100}%`,
                    width: `${(box[2] - box[0]) * 100}%`,
                    height: `${(box[3] - box[1]) * 100}%`,
                  }}
                >
                  <span className="hidden-label">
                    {fieldName(path)}: {text}
                  </span>
                </mark>
              ))}
          </figure>
        ))}
      </div>
    </section>
  );
}
