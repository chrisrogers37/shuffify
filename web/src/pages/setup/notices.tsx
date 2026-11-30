import type { ReactNode } from "react";
import { Link } from "react-router";
import type { ConnectNoticeCode } from "../../api/contracts";
import { useSetupSession } from "./parts";

function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="sh-spotify-setup-notice" role="alert">
      <p>
        <strong>{title}</strong>
      </p>
      {children && <p>{children}</p>}
    </div>
  );
}

function copy(code: ConnectNoticeCode, account: string | null) {
  switch (code) {
    case "access_denied":
      return (
        <Notice title="You cancelled before Spotify finished connecting.">
          Nothing has changed. Press Connect Spotify to try again.
        </Notice>
      );
    case "invalid_state":
      return (
        <Notice title="That connect attempt expired.">
          Press Connect Spotify again.
        </Notice>
      );
    case "missing_code":
      return (
        <Notice title="Spotify didn't finish connecting.">
          Press Connect Spotify again.
        </Notice>
      );
    case "oauth_failed":
      return (
        <Notice title="Spotify didn't finish connecting.">
          The sign-in expired or was already used. Press Connect Spotify to try
          again.
        </Notice>
      );
    case "spotify_user_not_allowed":
      return (
        <Notice title="This Spotify account isn't allowed on your app.">
          Add it under User Management (
          <Link to="/setup/2#allow-list">step 2</Link>), then try again.
        </Notice>
      );
    case "spotify_app_rejected":
      return (
        <Notice title="Spotify didn't recognise this app.">
          Check the client ID (<Link to="/setup/3">step 3</Link>). If the app
          was deleted, create a new one (<Link to="/setup/1">step 1</Link>).
        </Notice>
      );
    case "wrong_spotify_account":
      return (
        <Notice title="This isn't the Spotify account this workspace started with.">
          Connect {account ?? "the account you first connected"} to keep your
          routines and history. Switching to a different account isn't
          available yet.
        </Notice>
      );
    case "spotify_account_in_use_elsewhere":
      return (
        <Notice title="This Spotify account is already connected to another workspace.">
          Have you used Raccoon with another Google account? Log out and sign
          in with that one. Otherwise, connect a different Spotify account.
        </Notice>
      );
    case "spotify_error":
      return (
        <Notice title="Spotify returned an error before connecting.">
          Press Connect Spotify again.
        </Notice>
      );
    case "authentication_failed":
      return (
        <Notice title="Raccoon couldn't finish connecting.">
          Press Connect Spotify again.
        </Notice>
      );
  }
}

/** The last connect attempt's outcome, from the session, so it survives a reload. */
export function ConnectNotice() {
  const session = useSetupSession();
  const code = session?.setup.connect_notice;
  if (!session || !code) return null;
  return copy(code, session.setup.spotify_display_name);
}

/** The save's answer when another workspace already uses the app. */
export function AppInUseNotice() {
  return (
    <Notice title="This app is already used by another workspace.">
      Each Spotify app can belong to only one workspace, so create a new app (
      <Link to="/setup/1">step 1</Link>) and paste its client ID.
    </Notice>
  );
}

export { Notice };
