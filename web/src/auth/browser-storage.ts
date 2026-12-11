/** Actor-bound routine choices retained for a same-tab setup handoff. */
export const ROUTINE_CONTINUATION_KEY = "shuffify:react-routine-continuation:v1";
export const STARTER_DRAFT_KEY = "shuffify:starter-draft:v1";
export const STARTER_PENDING_KEY = "shuffify:starter-pending:v1";

export function clearRoutineContinuation() {
  try {
    for (const key of [ROUTINE_CONTINUATION_KEY, STARTER_DRAFT_KEY, STARTER_PENDING_KEY]) {
      window.sessionStorage.removeItem(key);
    }
  } catch {
    // Optional browser storage must not prevent native signout.
  }
}
