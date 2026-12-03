import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import type { ApiClient } from "../api/client";
import type { AuthNotice } from "../api/contracts";
import type { SessionState, SessionStore } from "./session-store";
import { State } from "../components/ui/States";
import { Button, ConsentCheckbox } from "../components/ui/controls";
import { Toast } from "../components/ui/Toast";
export type Services = { api: ApiClient; session: SessionStore };
const Context = createContext<Services | null>(null);
export function SessionProvider({
  services,
  children,
}: {
  services: Services;
  children: ReactNode;
}) {
  const snapshot = useSyncExternalStore(
    services.session.subscribe,
    services.session.getSnapshot,
    services.session.getSnapshot,
  );
  const [notice, setNotice] = useState<AuthNotice | null>(null);
  useEffect(() => {
    void services.session.load();
  }, [services]);
  useEffect(() => {
    if (snapshot.status === "ready" && snapshot.session.notice) {
      setNotice(snapshot.session.notice);
      services.session.consumeNotice();
    }
  }, [snapshot, services]);
  return (
    <Context value={services}>
      {children}
      {notice && (
        <Toast
          id={`auth-${notice.code}`}
          kind={notice.category === "error" ? "error" : "success"}
          message={notice.code === "invitation_required"
            ? "This Google account doesn’t have an invitation. Join the waitlist below or sign in with your invited account."
            : notice.message}
          onDismiss={() => setNotice(null)}
        />
      )}
    </Context>
  );
}
export function useServices() {
  const value = useContext(Context);
  if (!value) throw Error("SessionProvider is required");
  return value;
}
export function useSession() {
  const { session } = useServices();
  return useSyncExternalStore(
    session.subscribe,
    session.getSnapshot,
    session.getSnapshot,
  );
}
/** Every page reads Spotify, so the app opens once the person is signed in
 * and their workspace's Spotify connection can act. */
export function isConnected(snapshot: SessionState): boolean {
  return (
    snapshot.status === "ready" &&
    snapshot.session.signed_in &&
    snapshot.session.setup.spotify_connected
  );
}
export function AuthGuard({ children }: { children: ReactNode }) {
  const snapshot = useSession(),
    { session } = useServices(),
    signedIn = snapshot.status === "ready" && snapshot.session.signed_in,
    signed = isConnected(snapshot);
  const mounted = useRef(false);
  if (signed) mounted.current = true;
  return (
    <>
      {!signed && (
        <div className="sh-container sh-foundation-page">
          {snapshot.status === "pending" ? (
            <State kind="loading" title="Connecting your session…" />
          ) : snapshot.status === "error" ? (
            <State
              heading="h1"
              kind="error"
              title="Your session could not be loaded"
              action={
                <Button
                  onClick={() => {
                    void session.refresh();
                  }}
                >
                  Try again
                </Button>
              }
            >
              Please try again.
            </State>
          ) : signedIn ? (
            <State heading="h1" kind="empty" title="Connect Spotify">
              <p>Connect your Spotify account to use your playlists.</p>
              <form
                className="sh-reconnect-form"
                action="/spotify/connect"
                method="get"
                data-navigation
              >
                <Button type="submit">Connect Spotify</Button>
              </form>
              {snapshot.session.setup?.spotify_app === "broken" && (
                <p><Link to="/setup/problem">Review Spotify app settings</Link></p>
              )}
            </State>
          ) : (
            <State heading="h1" kind="empty" title="Sign in to continue">
              <p>Your session has ended. Sign in to continue.</p>
              <form
                className="sh-reconnect-form"
                action="/login"
                method="get"
                data-navigation
              >
                <ConsentCheckbox id="reconnect-consent" />
                <Button type="submit">Continue with Google</Button>
              </form>
            </State>
          )}
        </div>
      )}
      {(signed || mounted.current) && (
        <div hidden={!signed} inert={!signed}>
          {children}
        </div>
      )}
    </>
  );
}
