import type { ApiClient } from "../../api/client.ts";
import {
  ApiRequestError,
  NetworkError,
  ProtocolError,
  retryDeadline,
} from "../../api/errors.ts";
import type { SessionStore } from "../../auth/session-store.ts";
import { readAccount } from "../settings/account.ts";
import { loadInbox } from "./client.ts";
import type { InboxSummary } from "./client.ts";

function identity(session: SessionStore) {
  const state = session.getSnapshot();
  if (
    state.status !== "ready" ||
    !state.session.signed_in ||
    !state.session.setup.spotify_connected
  )
    return null;
  return JSON.stringify([state.session.user.id, state.session.workspace.id]);
}

type Page = {
  after: string | null;
  data: InboxSummary | null;
  error: string;
  retryUntil: number;
};
const initial: Page = { after: null, data: null, error: "", retryUntil: 0 };

function httpStatus(error: unknown) {
  return error instanceof ApiRequestError || error instanceof ProtocolError
    ? error.status
    : null;
}
function isDenied(error: unknown) {
  const status = httpStatus(error);
  return status === 401 || status === 403;
}

export function createInboxReader(api: ApiClient, session: SessionStore) {
  let owner = identity(session);
  let generation = 0;
  let page = initial;
  let latest: { after: string | null; data: InboxSummary } | null = null;
  let summaryRetry = 0;
  let accessRetry = 0;
  let current: AbortController | null = null;
  const listeners = new Set<() => void>();
  function publish(value: Page) {
    page = value;
    listeners.forEach((listener) => listener());
  }
  function leave() {
    current?.abort();
    current = null;
    publish(initial);
  }
  // Observe access even while the user is reviewing a destination in Workshop.
  session.subscribe(() => {
    const next = identity(session);
    if (next === owner) return;
    owner = next;
    generation++;
    latest = null;
    summaryRetry = 0;
    accessRetry = 0;
    leave();
  });

  async function read(after: string | null = null) {
    current?.abort();
    if (owner === null) return;
    const request = new AbortController();
    current = request;
    publish({ ...initial, after });
    // An inbox success already carries the workspace whose access was checked.
    // Even when logged in with the same account, a withdrawn grant cannot use
    // cached rows. The separate account-status read exposes that control.
    const state = session.getSnapshot();
    if (state.status !== "ready" || !state.session.signed_in) return;
    const workspace = state.session.workspace.id;
    const forget = () => {
      if (!request.signal.aborted) latest = null;
    };
    function failed(message: string, data: InboxSummary | null = null) {
      if (!request.signal.aborted)
        publish({
          after,
          data,
          error: message,
          retryUntil: Math.max(accessRetry, summaryRetry),
        });
    }
    const deniedMessage = "Your workspace does not have access to these finds.";
    const waitMessage = "Please wait before trying again.";
    async function checkSession() {
      try {
        return await session.revalidateOrThrow();
      } catch (error) {
        if (!request.signal.aborted)
          accessRetry = retryDeadline(error, Date.now()) ?? 0;
        return null;
      }
    }
    async function stale(message: string) {
      const cached = latest?.after === after ? latest.data : null;
      if (!cached) return failed(message);
      try {
        const account = await readAccount(api, request.signal, forget);
        if (request.signal.aborted) return;
        if (!account.connected || account.state !== "active") {
          forget();
          await checkSession();
          return failed(deniedMessage);
        }
        // The status DTO has no owner field. Reconfirm the session after it.
        const confirmed = await checkSession();
        if (
          confirmed?.signed_in &&
          confirmed.setup.spotify_connected &&
          confirmed.workspace.id === cached.workspace_id
        )
          return failed(message, cached);
      } catch (error) {
        if (request.signal.aborted) return;
        accessRetry = retryDeadline(error, Date.now()) ?? 0;
        if (isDenied(error)) {
          forget();
          await checkSession();
          return failed(deniedMessage);
        }
      }
      failed("Your workspace access could not be checked.");
    }
    if (Date.now() < accessRetry) return failed(waitMessage);
    if (Date.now() < summaryRetry) return stale(waitMessage);
    try {
      // Defer the read through effect cleanup on a superseded route entry.
      await Promise.resolve();
      if (request.signal.aborted) return;
      const data = await loadInbox(api, after, request.signal, forget);
      if (request.signal.aborted) return;
      if (data.workspace_id !== workspace) {
        forget();
        await checkSession();
        return failed("The workspace changed. Check new finds again.");
      }
      if (after !== null && !data.destinations.length) {
        forget();
        return read();
      }
      latest = { after, data };
      publish({ ...initial, after, data });
    } catch (error) {
      if (request.signal.aborted) return;
      if (isDenied(error)) {
        forget();
        await checkSession();
        return failed(deniedMessage);
      }
      summaryRetry = retryDeadline(error, Date.now()) ?? 0;
      const status = httpStatus(error);
      const transient =
        error instanceof NetworkError ||
        status === 408 ||
        status === 429 ||
        (status !== null && status >= 500);
      if (transient) return stale("New finds could not be loaded.");
      failed("New finds could not be loaded.");
    }
  }

  return {
    getSnapshot: () => page,
    getScopeGeneration: () => generation,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    read,
    leave,
  };
}
