import { useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router";
import { useSession, useServices } from "../../auth/SessionProvider";
import { State } from "../../components/ui/States";
import { Button, Input } from "../../components/ui/controls";
import type { ConnectNoticeCode } from "../../api/contracts";

const notices: Record<ConnectNoticeCode, string> = {
  access_denied: "Spotify authorization was canceled.",
  invalid_state: "This connection attempt expired. Start a new one.",
  missing_code: "Spotify returned without completing the connection.",
  oauth_failed: "Spotify could not complete the connection.",
  authentication_failed: "Your Spotify connection could not be saved.",
  spotify_error: "Spotify could not complete the connection.",
  spotify_app_rejected: "Spotify did not accept this app. Check its Dashboard settings.",
  spotify_user_not_allowed: "Add your Spotify account to the app’s user list, then reconnect.",
  wrong_spotify_account: "Reconnect using the Spotify account linked to this workspace.",
  spotify_account_in_use_elsewhere: "This Spotify account is already connected to another workspace.",
  app_in_use_elsewhere: "This app is already connected to another workspace. Choose another app.",
};

export function SpotifyAppSetup() {
  const snapshot = useSession();
  const { api, session } = useServices();
  const { pathname } = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (snapshot.status === "pending")
    return <State heading="h1" kind="loading" title="Loading Spotify setup…" />;
  if (snapshot.status === "error")
    return <State heading="h1" kind="error" title="Your session could not be loaded" action={<Button onClick={() => void session.refresh()}>Try again</Button>} />;
  if (!snapshot.session.signed_in)
    return <State heading="h1" kind="empty" title="Sign in to set up Spotify" action={<Link to="/">Continue to sign in</Link>} />;
  const setup = snapshot.session.setup;
  const retry = pathname !== "/setup/3" && (setup.spotify_app_pending || setup.spotify_app !== "none");
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const input = event.currentTarget.elements.namedItem("dashboard_url") as HTMLInputElement;
    const url = input.value.trim();
    if (!/^https:\/\/developer\.spotify\.com\/dashboard\/[a-fA-F0-9]{32}(?:\/settings)?\/?$/.test(url)) {
      input.value = "";
      input.focus();
      setError("Open your app in the Spotify Developer Dashboard and copy its page URL from the address bar.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.request("/api/workspace/spotify-app", { method: "PUT", json: { dashboard_url: url } });
      window.location.assign("/spotify/connect");
    } catch {
      setError("Your app could not be prepared. Check the page URL and try again.");
      setBusy(false);
    }
  }
  return (
    <section className="sh-container sh-foundation-page sh-spotify-setup">
      <header className="sh-foundation-heading"><h1>Connect your Spotify app</h1></header>
      {setup.broken_reason && !setup.connect_notice && (
        <p role="status">{{
          app_rejected: notices.spotify_app_rejected,
          access_revoked: "Your Spotify access has expired. Reconnect to resume your workspace.",
          user_not_allowed: notices.spotify_user_not_allowed,
        }[setup.broken_reason]}</p>
      )}
      {setup.connect_notice && <p role="status">{notices[setup.connect_notice]}</p>}
      {retry && <p className="sh-foundation-actions"><a className="sh-button-secondary" href="/spotify/connect">Retry connection</a></p>}
      <form className="sh-foundation-card" onSubmit={save} autoComplete="off">
        <p>Open your app in the <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noreferrer">Spotify Developer Dashboard</a>.</p>
        {setup.redirect_url ? (
          <p>Save this redirect URI in the app’s settings. <code>{setup.redirect_url}</code></p>
        ) : <p role="alert">The site administrator needs to configure the Spotify redirect URI.</p>}
        <div className="sh-foundation-fields">
          <label className="sh-field">
            <span className="sh-field-label">Dashboard app URL</span>
            <Input name="dashboard_url" type="text" inputMode="url" autoCapitalize="none" spellCheck={false} required aria-describedby="dashboard-help" />
          </label>
          <p className="sh-field-help" id="dashboard-help">Copy the app page address from your browser. Keep your client secret in Spotify.</p>
        </div>
        {error && <p className="sh-field-error" role="alert">{error}</p>}
        <Button type="submit" busy={busy} disabled={!setup.redirect_url}>{busy ? "Connecting…" : "Continue to Spotify"}</Button>
      </form>
      {setup.spotify_connected && <p className="sh-foundation-actions"><Link to="/library">Return to Library</Link></p>}
    </section>
  );
}
