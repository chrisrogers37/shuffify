import { useRef, useState } from "react";
import { Navigate } from "react-router";
import type { SessionContext } from "../api/contracts";
import {
  AuthGuard,
  useServices,
  useSession,
} from "../auth/SessionProvider";
import { AppShell } from "../shell/Shell";
import { Button } from "../components/ui/controls";
import { ActivityEmail } from "../pages/settings/ActivityEmail";
import { AccountControls } from "../pages/settings/AccountControls";
import type { AccountStatus } from "../pages/settings/account";
import { WaitlistPage } from "../pages/ops/WaitlistPage";
import { SettingsPage } from "../pages/settings/SettingsPage";

function SettingsRoute() {
  const snapshot = useSession();
  const signedIn = snapshot.status === "ready" && snapshot.session.signed_in
    ? snapshot.session : null;
  const identity = useRef<string | null>(null);
  // Keep a draft through session loss, scoped to the identity that owns it.
  if (signedIn) identity.current = JSON.stringify([signedIn.user.id, signedIn.workspace.id]);
  return <WorkspaceSettings key={identity.current} signedIn={signedIn} showSessionCheck={snapshot.status === "ready"} />;
}

function WorkspaceSettings({
  signedIn,
  showSessionCheck,
}: {
  signedIn: Extract<SessionContext, { signed_in: true }> | null;
  showSessionCheck: boolean;
}) {
  const { session } = useServices();
  const connected = useRef(false);
  const [account, setAccount] = useState<AccountStatus | null>(null);
  const [sessionPresent, setSessionPresent] = useState(!!signedIn);
  if (sessionPresent !== !!signedIn) {
    setSessionPresent(!!signedIn);
    setAccount(null);
  }
  const linked = account?.state === "active" && account.connected;
  const showPreferences = !!signedIn?.setup.spotify_connected && linked;
  if (showPreferences) connected.current = true;
  const retainPreferences = connected.current && (account === null || linked);

  return (
    <AppShell>
      {!signedIn && (
        <AuthGuard>
          <></>
        </AuthGuard>
      )}
      {(signedIn || connected.current) && (
        <div className="sh-container sh-settings-page" hidden={!signedIn} inert={!signedIn}>
          <div className="sh-settings-content">
            <header className="sh-settings-heading">
              <h1 className="sh-heading" tabIndex={-1}>Settings</h1>
              {showPreferences && <p className="sh-text-muted">Your preferences for shuffling, saved history, and your library.</p>}
            </header>
            {retainPreferences && (
              <div hidden={!showPreferences} inert={!showPreferences}>
                <SettingsPage />
              </div>
            )}
            {signedIn?.activity_email_settings_enabled && account?.state === "active" && (
              <ActivityEmail workspaceId={signedIn.workspace.id} />
            )}
            {signedIn && (
              <section className="sh-settings-section sh-settings-account" aria-labelledby="account-settings-title">
                <h2 className="sh-heading" id="account-settings-title">Account</h2>
                <p className="sh-text-muted">
                  {showPreferences ? "Connected as " : "Signed in as "}
                  <strong className="sh-settings-account-name">{signedIn.user.display_name || signedIn.user.id}</strong>.
                </p>
                <AccountControls account={account} onStatus={setAccount} />
                {showPreferences && (
                  <>
                    <p><a href="/setup/3">Change Spotify app</a></p>
                    <dl className="sh-settings-unavailable">
                      <div>
                        <dt className="sh-field-label">Appearance</dt>
                        <dd className="sh-field-help">Theme selection is not available yet. Your saved preference is preserved.</dd>
                      </div>
                      {!signedIn.activity_email_settings_enabled && <div>
                        <dt className="sh-field-label">Routine notifications</dt>
                        <dd className="sh-field-help">Notifications are not available yet. Your saved preference is preserved.</dd>
                      </div>}
                    </dl>
                  </>
                )}
                <form id="settings-logout-form" action="/logout" method="post" data-navigation data-app-logout>
                  <input type="hidden" name="csrf_token" value={signedIn.csrf_token} />
                  <Button type="submit" variant="secondary">Log out</Button>
                </form>
              </section>
            )}
          </div>
        </div>
      )}
      {connected.current && showSessionCheck && !signedIn && (
        <div className="sh-container sh-settings-reconnect">
          <p>Your unsaved settings stay on this page while it remains open.</p>
          <Button variant="secondary" onClick={() => void session.refresh()}>Check connection</Button>
        </div>
      )}
    </AppShell>
  );
}

export function settingsRoutes() {
  return [
    { path: "/settings", element: <SettingsRoute /> },
    { path: "/ops", element: <Navigate to="/ops/waitlist" replace /> },
    { path: "/ops/waitlist", element: <WaitlistPage /> },
  ];
}
