"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState } from "react";

export type LiveState = "connecting" | "live" | "offline";
const LiveContext = createContext<LiveState>("connecting");
export const useLiveState = () => useContext(LiveContext);

/**
 * Keeps one event stream open and refreshes what is on screen when something changes.
 * The events say which invoice changed; the data itself is always loaded from the API.
 */
export function LiveUpdates({ children }: { children: React.ReactNode }) {
  const queries = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");

  useEffect(() => {
    const source = new EventSource("/api/events");
    const refresh = (event: MessageEvent<string>) => {
      const { invoice_id: id } = JSON.parse(event.data) as { invoice_id?: string };
      void queries.invalidateQueries({ queryKey: ["invoices"] });
      void queries.invalidateQueries({ queryKey: id ? ["invoice", id] : ["invoice"] });
    };
    source.addEventListener("hello", () => setState("live"));
    for (const kind of ["status", "read", "resync"]) source.addEventListener(kind, refresh);
    source.onerror = () => setState("offline"); // the browser reconnects by itself
    return () => source.close();
  }, [queries]);

  return <LiveContext value={state}>{children}</LiveContext>;
}
