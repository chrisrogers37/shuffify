import type { SessionContext } from "../api/contracts.ts";
export type SessionState =
  | { status: "pending" }
  | { status: "ready"; session: SessionContext }
  | { status: "error"; error: Error };
export function createSessionStore(
  fetchSession: (signal?: AbortSignal) => Promise<SessionContext>,
) {
  let state: SessionState = { status: "pending" };
  let pending: Promise<void> | undefined;
  let revalidating: Promise<SessionContext | null> | undefined;
  const listeners = new Set<() => void>();
  const update = (value: SessionState) => {
    state = value;
    listeners.forEach((listener) => listener());
  };
  const load = () => {
    if (pending) return pending;
    if (state.status === "ready") return Promise.resolve();
    pending = fetchSession()
      .then(
        (session) => update({ status: "ready", session }),
        (error) =>
          update({
            status: "error",
            error:
              error instanceof Error ? error : new Error("Session unavailable"),
          }),
      )
      .finally(() => {
        pending = undefined;
      });
    return pending;
  };
  return {
    getSnapshot: () => state,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    load,
    refresh: () => {
      update({ status: "pending" });
      return load();
    },
    /** Reads the session again while the current snapshot stays in place; null when the read fails. */
    revalidate: (signal?: AbortSignal, isCurrent = () => true) => {
      // A view returning to the foreground needs a read started after it returned.
      const reread = () => fetchSession(signal)
        .then(
          (session) => {
            if (signal?.aborted || !isCurrent()) return null;
            update({ status: "ready", session });
            return session;
          },
          () => null,
        );
      if (signal) return reread();
      revalidating ??= reread().finally(() => {
        revalidating = undefined;
      });
      return revalidating;
    },
    consumeNotice: () => {
      if (state.status === "ready" && state.session.notice)
        update({
          status: "ready",
          session: { ...state.session, notice: null },
        });
    },
  };
}
export type SessionStore = ReturnType<typeof createSessionStore>;
