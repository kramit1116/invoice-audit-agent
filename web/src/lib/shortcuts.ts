"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";

const STORAGE_KEY = "shortcuts";
const listeners = new Set<() => void>();

const read = () => {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "off";
  } catch {
    return true;
  }
};

/** Single-key shortcuts can be switched off (WCAG 2.1.4), for example for speech input. */
export function useShortcutSetting(): [boolean, (on: boolean) => void] {
  const enabled = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    read,
    () => true,
  );
  const change = (on: boolean) => {
    localStorage.setItem(STORAGE_KEY, on ? "on" : "off");
    listeners.forEach((listener) => listener());
  };
  return [enabled, change];
}

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));

export function useShortcuts(keys: Record<string, (event: KeyboardEvent) => void>, active = true) {
  const [enabled] = useShortcutSetting();
  const latest = useRef(keys);
  useEffect(() => {
    latest.current = keys;
  });
  useEffect(() => {
    if (!enabled || !active) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
      if (isTyping(event.target) || document.querySelector("dialog[open]")) return;
      const action = latest.current[event.key];
      if (!action) return;
      event.preventDefault();
      action(event);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [enabled, active]);
}
