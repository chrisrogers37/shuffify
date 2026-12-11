import { createApiClient } from "../api/client.ts";
import type { Transport } from "../api/transport";
import { createSessionStore } from "../auth/session-store.ts";
import { createInboxReader } from "../pages/inbox/reader.ts";
import type { Services } from "../auth/SessionProvider";
export function createServices(transport?: Transport): Services {
  let services: Services;
  const api = createApiClient({
    ...(transport ? { transport } : {}),
    getCsrfToken: () => {
      const state = services.session.getSnapshot();
      return state.status === "ready" && state.session.signed_in
        ? state.session.csrf_token
        : null;
    },
    refreshCsrfToken: async () => {
      const session = await services.session.revalidate();
      return session && session.signed_in ? session.csrf_token : null;
    },
    onUnauthorized: () => {
      void services.session.refresh();
    },
  });
  const session = createSessionStore((signal) => api.getSession({ signal: signal ?? null }));
  services = { api, session, inbox: createInboxReader(api, session) };
  return services;
}
