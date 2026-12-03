import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button, Input } from "../../components/ui/controls";
import { readWaitlistEnabled, submitWaitlistRequest } from "./waitlist-api";

export function WaitlistForm() {
  const form = useRef<HTMLFormElement>(null);
  const sending = useRef(false);
  const [state, setState] = useState<"idle" | "sending" | "joined" | "unavailable" | "error">("idle");

  const [enabled, setEnabled] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void readWaitlistEnabled(controller.signal).then((open) => {
      if (!controller.signal.aborted) setEnabled(open);
    }, () => {});
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending.current || state === "joined") return;
    const email = new FormData(event.currentTarget).get("email");
    if (typeof email !== "string" || !email.trim()) return;
    sending.current = true;
    setState("sending");
    try {
      const result = await submitWaitlistRequest({ email: email.trim() });
      if (result === "unavailable") {
        form.current?.reset();
        setState("unavailable");
        return;
      }
      if (result !== "accepted") {
        setState("error");
        return;
      }
      form.current?.reset();
      setState("joined");
    } catch {
      setState("error");
    } finally {
      sending.current = false;
    }
  }

  if (!enabled) return null;

  return (
    <section className="sh-waitlist" aria-labelledby="waitlist-title" id="waitlist">
      <h2 id="waitlist-title">Waiting for an invitation?</h2>
      <p className="sh-landing-data-note">
        Use the email address you’ll sign in with on Google. Read how we use it in the{" "}
        <a href="/privacy#data-we-collect" target="_blank" rel="noopener noreferrer">Privacy Policy</a>.
      </p>
      {state === "unavailable" ? (
        <p role="status">The waitlist is closed right now.</p>
      ) : (
        <form ref={form} className="sh-landing-connect" method="post" onSubmit={(event) => void submit(event)}>
          <label className="sh-field">
            <span className="sh-field-label">Email address</span>
            <Input name="email" type="email" autoComplete="email" required maxLength={254} disabled={state === "sending" || state === "joined"} />
          </label>
          <Button type="submit" variant="secondary" busy={state === "sending"} disabled={state === "joined"}>Join the waitlist</Button>
          {state === "joined" && <p role="status">Thanks. If invited, you’ll hear from us at that address.</p>}
          {state === "error" && <p role="alert">We couldn’t confirm your request. Check your email address and try again.</p>}
        </form>
      )}
    </section>
  );
}
