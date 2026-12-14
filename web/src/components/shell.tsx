"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { api, ApiError } from "@/lib/api";
import { LiveUpdates, useLiveState } from "@/lib/live";
import { useShortcuts } from "@/lib/shortcuts";
import { HelpDialog } from "./help-dialog";
import styles from "./shell.module.css";
import { Failure, Loading } from "./states";

const LINKS = [
  { href: "/queue", name: "Invoices", also: "/invoices" },
  { href: "/evaluation", name: "Evaluation" },
  { href: "/admin", name: "Administration", admin: true },
];

/** Frame around every signed-in page. */
export function Shell({ children }: { children: React.ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: Infinity });
  const path = usePathname();
  const router = useRouter();
  const signedOut = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (signedOut) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [signedOut, path, router]);

  if (me.isPending || signedOut) return <Loading label="Opening your invoices" />;
  if (me.isError) return <Failure error={me.error} retry={() => void me.refetch()} />;
  return (
    <LiveUpdates>
      <Header name={me.data.name} isAdmin={me.data.role === "admin"} path={path} />
      <main id="content" className={styles.main} tabIndex={-1}>
        {children}
      </main>
    </LiveUpdates>
  );
}

function Header({ name, isAdmin, path }: { name: string; isAdmin: boolean; path: string }) {
  const help = useRef<HTMLDialogElement>(null);
  const queries = useQueryClient();
  const router = useRouter();
  const live = useLiveState();
  useShortcuts({ "?": () => help.current?.showModal() });

  async function leave() {
    await api.logout().catch(() => undefined);
    queries.clear();
    router.replace("/login");
  }

  return (
    <header className={styles.header}>
      <a className={styles.skip} href="#content">
        Skip to content
      </a>
      <Link className={styles.name} href="/queue">
        Invoice audit
      </Link>
      <nav aria-label="Main">
        <ul className={styles.links}>
          {LINKS.filter((link) => !link.admin || isAdmin).map((link) => {
            const here = path.startsWith(link.href) || (link.also && path.startsWith(link.also));
            return (
              <li key={link.href}>
                <Link href={link.href} aria-current={here ? "page" : undefined}>
                  {link.name}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className={styles.person}>
        {live === "offline" && (
          <span className={styles.offline} role="status">
            Reconnecting
          </span>
        )}
        <button type="button" className={styles.plain} onClick={() => help.current?.showModal()}>
          Keys
        </button>
        <span className={styles.who}>{name}</span>
        <button type="button" className={styles.plain} onClick={() => void leave()}>
          Sign out
        </button>
      </div>
      <HelpDialog ref={help} />
    </header>
  );
}
