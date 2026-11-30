import type { ReactNode } from "react";
import { Link } from "react-router";
import type { BrokenReason } from "../../api/contracts";
import { ConnectNotice } from "./notices";
import { PausedBanner, Panel, useSetupSession } from "./parts";
import { ConnectForm } from "./StepFour";

function Fix({
  badge,
  title,
  children,
}: {
  badge: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="sh-surface sh-spotify-setup-panel">
      <p className="sh-spotify-setup-badge">{badge}</p>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

const restart = (primary: boolean) => (
  <Link className={primary ? "sh-button" : "sh-button-secondary"} to="/setup/1">
    Start setup again
  </Link>
);

function fix(reason: BrokenReason, account: string | null) {
  const original = account ?? "the account you first connected";
  switch (reason) {
    case "app_rejected":
      return (
        <Fix badge="Spotify no longer recognises your app" title="Create a new Spotify app">
          <p>
            This usually means the app was deleted in Spotify's dashboard. Make
            a new one and connect through it. Your routines and history stay.
          </p>
          <ol className="sh-spotify-setup-steps">
            <li>
              Create an app in the dashboard (Spotify Premium is required). If
              the old one still exists, delete it first.
            </li>
            <li>
              Add the redirect URL and your account, then paste the new client
              ID.
            </li>
            <li>
              Connect Spotify with the same account as before
              {account ? `, ${account}` : ""}.
            </li>
          </ol>
          {restart(true)}
        </Fix>
      );
    case "access_revoked":
      return (
        <Fix badge="Spotify access was removed" title="Connect Spotify again">
          <p>
            Spotify no longer accepts Raccoon's access through the app you
            created for Raccoon, for example after it was removed from your
            Spotify account's Apps page. Connect {original} again through the
            same app.
          </p>
          <ConnectForm />
          {restart(false)}
        </Fix>
      );
    case "user_not_allowed":
      return (
        <Fix
          badge="Your account isn't on your app's list"
          title="Add your account to your app"
        >
          <p>
            Spotify says {account ?? "your Spotify account"} isn't listed under{" "}
            <strong>User Management</strong> in your app. Add its name and email
            there (an app allows five accounts), then connect again.{" "}
            <Link to="/setup/2#allow-list">How to add it (step 2)</Link>
          </p>
          <ConnectForm />
          {restart(false)}
        </Fix>
      );
  }
}

/** Where a broken workspace lands: what stopped, what's paused, and the fix. */
export function ProblemPage() {
  const session = useSetupSession();
  if (!session) return null;
  const { broken_reason: reason, spotify_display_name: account } = session.setup;
  return (
    <div className="sh-container sh-spotify-setup-page">
      <header className="sh-spotify-setup-intro">
        <p className="sh-eyebrow sh-spotify-setup-eyebrow-error">
          Spotify connection
        </p>
        <h1 tabIndex={-1}>Uh oh, Spotify stopped accepting your app</h1>
        <p className="sh-spotify-setup-lead">
          Nothing will run on your playlists until this is fixed. Once it is,
          Activity shows any run that failed, with its snapshot.
        </p>
      </header>
      <PausedBanner />
      <ConnectNotice />
      {reason && fix(reason, account)}
      <Panel title="Not the problem?">
        <p>
          Swap in a different Spotify app instead. Delete the old one in
          Spotify's dashboard first, because Spotify allows one per person.
          You'll go back through setup and reconnect; your routines and history
          stay.
        </p>
        <Link className="sh-button-secondary" to="/setup/1">
          Use a different app
        </Link>
      </Panel>
    </div>
  );
}
