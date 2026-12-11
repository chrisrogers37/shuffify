import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { SessionContext } from "../api/contracts";
import { useServices, useSession } from "./SessionProvider";

function connectedIdentity(session: SessionContext) {
  return session.signed_in && session.setup.spotify_connected
    ? JSON.stringify([session.user.id, session.workspace.id])
    : null;
}

export function useProofReadAuthority() {
  const { session } = useServices();
  const snapshot = useSession();
  const identity = snapshot.status === "ready" ? connectedIdentity(snapshot.session) : null;
  const [view, setView] = useState<{ identity: string; signal: AbortSignal } | "error" | null>(null);
  const retry = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!identity) return;
    const owner = identity;
    let current: AbortController | null = null;

    function suspend() {
      current?.abort();
      current = null;
      // pagehide can freeze this document immediately into the back/forward cache.
      flushSync(() => setView(null));
    }

    function resume() {
      suspend();
      if (document.visibilityState !== "visible") return;
      const controller = new AbortController();
      current = controller;
      const isCurrent = () => current === controller;
      void session.revalidate(controller.signal, isCurrent).then((fresh) => {
        if (!isCurrent()) return;
        if (!fresh) setView("error");
        else if (owner === connectedIdentity(fresh))
          setView({ identity: owner, signal: controller.signal });
      });
    }

    function restore(event: PageTransitionEvent) {
      if (event.persisted) resume();
    }

    if (document.visibilityState === "visible") {
      // The route just opened under an already loaded session. Its proof reads still go to the server.
      current = new AbortController();
      setView({ identity, signal: current.signal });
    }
    retry.current = resume;
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("pagehide", suspend);
    window.addEventListener("pageshow", restore);
    return () => {
      current = null;
      retry.current = null;
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("pagehide", suspend);
      window.removeEventListener("pageshow", restore);
    };
  }, [identity, session]);

  return {
    signal: view && view !== "error" && view.identity === identity && !view.signal.aborted ? view.signal : null,
    failed: view === "error",
    recheck: () => retry.current?.(),
  };
}
