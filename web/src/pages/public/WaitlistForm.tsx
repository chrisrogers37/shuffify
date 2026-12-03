import { useRef, useState, type FormEvent } from "react";
import { Button, Input } from "../../components/ui/controls";

import { submitWaitlistRequest } from "./waitlist-api";

export function WaitlistForm() {
  const form = useRef<HTMLFormElement>(null);
  const sending = useRef(false);
  const [state, setState] = useState<"idle" | "sending" | "joined" | "error">("idle");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending.current || state === "joined") return;
    const email = String(new FormData(event.currentTarget).get("email")).trim();
    sending.current = true;
    setState("sending");
    try {
      if (!(await submitWaitlistRequest("signup", { email }))) {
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

  return (
    <section aria-labelledby="waitlist-title" id="waitlist">
      <h2 id="waitlist-title">Join the waitlist</h2>
      <p className="sh-landing-data-note">Use the email address you’ll sign in with on Google.</p>
      <form ref={form} className="sh-landing-connect" onSubmit={(event) => void submit(event)}>
        <label className="sh-field">
          <span className="sh-field-label">Email address</span>
          <Input name="email" type="email" autoComplete="email" required maxLength={254} disabled={state === "sending" || state === "joined"} />
        </label>
        <Button type="submit" variant="secondary" busy={state === "sending"} disabled={state === "joined"}>Join the waitlist</Button>
        {state === "joined" && <p role="status">Thanks. If invited, you’ll hear from us at that address.</p>}
        {state === "error" && <p role="alert">We couldn’t confirm your request. Check your email address and try again.</p>}
      </form>
    </section>
  );
}
