import { useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Button, ConsentCheckbox } from "../../components/ui/controls";
import { submitWaitlistRequest } from "./waitlist-api";

export function InvitePage() {
  const [invitation, setInvitation] = useState<{ token: string | null; revision: number }>({
    token: null,
    revision: 0,
  });
  useLayoutEffect(() => {
    function captureFragment() {
      const fragment = window.location.hash;
      if (!fragment) return;
      const token = new URLSearchParams(fragment.slice(1)).get("token");
      window.history.replaceState(window.history.state, "", window.location.pathname);
      setInvitation((previous) => ({ token, revision: previous.revision + 1 }));
    }
    captureFragment();
    window.addEventListener("hashchange", captureFragment);
    return () => window.removeEventListener("hashchange", captureFragment);
  }, []);
  return <InvitationForm key={invitation.revision} token={invitation.token} />;
}

function InvitationForm({ token }: { token: string | null }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sending = useRef(false);
  const current = useRef(false);

  useLayoutEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);

  async function claim(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token || sending.current || new FormData(event.currentTarget).get("legal_consent") !== "1") return;
    sending.current = true;
    setBusy(true);
    setError("");
    let handingOff = false;
    try {
      const result = await submitWaitlistRequest({ token });
      if (!current.current) return;
      if (result === "accepted") {
        window.location.assign("/login?legal_consent=1");
        handingOff = true;
        return;
      }
      setError(result === "unavailable"
        ? "Invitations are closed right now."
        : "We couldn’t accept this invitation. Check that the link is current and try again.");
    } catch {
      if (current.current) setError("We couldn’t confirm your invitation. Try again in a moment.");
    } finally {
      if (current.current && !handingOff) {
        sending.current = false;
        setBusy(false);
      }
    }
  }

  return (
    <section className="sh-container sh-foundation-page">
      <header className="sh-foundation-heading">
        <h1 className="sh-heading" tabIndex={-1}>Accept your raccoon.fm invitation</h1>
      </header>
      {token ? (
        <form className="sh-foundation-card" onSubmit={(event) => void claim(event)}>
          <p>Sign in with the Google account for the email address that received this invitation.</p>
          <ConsentCheckbox id="invite-consent" />
          <Button type="submit" busy={busy}>Continue with Google</Button>
          {error && <p role="alert">{error}</p>}
        </form>
      ) : (
        <p>This page needs the full invitation link from your email. If Google manages the invited mailbox, you can also <Link to="/signin">sign in directly</Link>.</p>
      )}
    </section>
  );
}
