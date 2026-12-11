import type { SessionState } from "./session-store.ts";

export function confirmedWorkspace(snapshot: SessionState, actor: string) {
  return snapshot.status === "ready" &&
    snapshot.session.signed_in &&
    snapshot.session.user.id === actor
    ? snapshot.session.workspace.id
    : null;
}
