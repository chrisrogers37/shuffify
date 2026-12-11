import type { SessionContext } from "../api/contracts.ts";
export type SessionState =
  | { status: "pending" }
  | { status: "ready"; session: SessionContext }
  | { status: "error"; error: Error };
export function createSessionStore(
  fetchSession: () => Promise<SessionContext>,
) {
  let state: SessionState = { status: "pending" };
  let pending: Promise<void> | undefined;
  let revalidating: Promise<SessionContext | null> | undefined;
  let generation = 0;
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
  function revalidate(): Promise<SessionContext | null> {
    if (pending)
      return pending.then(() => {
        if (state.status === "error") throw state.error;
        return state.status === "ready" ? state.session : null;
      });
    const started = generation;
    revalidating ??= fetchSession()
      .then((session) => {
        if (started !== generation) return null;
        update({ status: "ready", session });
        return session;
      })
      .finally(() => {
        if (started === generation) revalidating = undefined;
      });
    return revalidating;
  }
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
      generation++;
      revalidating = undefined;
      update({ status: "pending" });
      return load();
    },
    // Existing callers use null for an unavailable session. Readers observing
    // Retry-After need the original HTTP error from the same shared request.
    revalidate: () => revalidate().catch(() => null),
    revalidateOrThrow: revalidate,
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
