import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Button, ConsentCheckbox } from "../../components/ui/controls";
import { submitWaitlistRequest } from "./waitlist-api";

export function InvitePage() {
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get("token"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sending = useRef(false);

  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }, []);

  async function claim(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token || sending.current) return;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      if (await submitWaitlistRequest("claim", { token }) === "accepted") {
        window.location.assign("/login?legal_consent=1");
        return;
      }
      setError("We couldn’t accept this invitation. Check that the link is current and try again.");
    } catch {
      setError("We couldn’t confirm your invitation. Try again in a moment.");
    }
    sending.current = false;
    setBusy(false);
  }

  return (
    <section className="sh-container sh-foundation-page">
      <header className="sh-foundation-heading">
        <h1 className="sh-heading" tabIndex={-1}>Accept your Raccoon invitation</h1>
      </header>
      {token ? (
        <form className="sh-foundation-card" onSubmit={(event) => void claim(event)}>
          <p>Sign in with the Google account for the email address that received this invitation.</p>
          <ConsentCheckbox id="invite-consent" />
          <Button type="submit" busy={busy}>Continue with Google</Button>
          {error && <p role="alert">{error}</p>}
        </form>
      ) : (
        <p>This page needs the full invitation link from your email. <Link to="/">Return to Raccoon</Link> to check current access options.</p>
      )}
    </section>
  );
}
