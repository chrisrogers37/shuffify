import { createContext, useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { SessionContext } from "../api/contracts";
import { useServices, useSession } from "./SessionProvider";

type Owner = { actor: string; key: string; grant: string | undefined };
type Checked = { session: SessionContext; signal: AbortSignal };
export const ProofScopeContext = createContext<string | null>(null);

function identity(session: SessionContext) {
  return session.signed_in
    ? JSON.stringify([
        session.user.id, session.workspace.id, session.setup.spotify_connected, session.setup.spotify_grant_scope,
      ])
    : null;
}

export function useProofReadAuthority() {
  const { session } = useServices();
  const snapshot = useSession();
  const [checked, setChecked] = useState<(Checked & { owner: Owner | null }) | "error" | null>(null);
  const [owner, setOwner] = useState<Owner | null>(null);
  const retry = useRef<((sync?: boolean) => void) | null>(null);
  const invalid = useRef<(() => void) | null>(null);
  const recheck = useCallback(() => retry.current?.(), []);
  const reject = useCallback(() => invalid.current?.(), []);

  useEffect(() => {
    let current: AbortController | null = null;

    function suspend(sync = true) {
      current?.abort();
      current = null;
      // pagehide can freeze this document immediately into the back/forward cache.
      if (sync) flushSync(() => setChecked(null));
      else setChecked(null);
    }

    async function check(controller: AbortController) {
      const signal = controller.signal;
      const isCurrent = () => current === controller;
      // Wait for initial shell startup, then make a new read even on a normal SPA entry.
      await session.load();
      if (!isCurrent()) return;
      const fresh = await session.revalidate(signal, isCurrent);
      if (!isCurrent()) return;
      if (!fresh) {
        setChecked("error");
        return;
      }
      if (!fresh.signed_in || !fresh.setup.spotify_connected) {
        setOwner(null);
        setChecked({ session: fresh, signal, owner: null });
        return;
      }
      const grant = fresh.setup.spotify_grant_scope;
      if (grant === null) {
        setChecked("error");
        return;
      }
      // A legacy response can show fresh ordinary data, but cannot identify a grant across checks.
      const key = JSON.stringify([identity(fresh), grant === undefined ? crypto.randomUUID() : grant]);
      const next = { actor: fresh.user.id, key, grant };
      setOwner(next);
      setChecked({ session: fresh, signal, owner: next });
    }

    function start() {
      if (document.visibilityState !== "visible") return;
      current = new AbortController();
      void check(current);
    }

    function resume(sync = true) {
      suspend(sync);
      start();
    }

    const leave = () => suspend();
    const visibility = () => resume();
    function restore(event: PageTransitionEvent) {
      if (event.persisted) resume();
    }

    start();
    retry.current = resume;
    invalid.current = () => {
      current?.abort();
      current = null;
      flushSync(() => setChecked("error"));
    };
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", leave);
    window.addEventListener("pageshow", restore);
    return () => {
      // Ordinary SPA navigation lets GETs finish. Only a live check can publish.
      current = null;
      retry.current = null;
      invalid.current = null;
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", leave);
      window.removeEventListener("pageshow", restore);
    };
  }, [session]);

  const mismatched = !!checked && checked !== "error" &&
    snapshot.status === "ready" && identity(snapshot.session) !== identity(checked.session);
  useEffect(() => {
    if (mismatched) retry.current?.(false);
  }, [mismatched]);
  const current = checked && checked !== "error" && !mismatched && snapshot.status === "ready" &&
    !checked.signal.aborted ? checked : null;

  return {
    owner,
    session: current?.session ?? null,
    signal: current?.owner ? current.signal : null,
    failed: checked === "error",
    recheck,
    reject,
  };
}
