import { useEffect, useRef, useState, type FormEvent } from "react";
import { useServices, useSession } from "../../auth/SessionProvider";
import { AppShell } from "../../shell/Shell";
import { Button, Field, Input } from "../../components/ui/controls";
import { ApiRequestError, isOutcomeUnknown } from "../../api/errors";

const stateLabels = {
  waiting: "Waiting",
  admitted: "Admitted",
  emailed: "Emailed",
  signed_up: "Signed up",
} as const;
const deliveryLabels = {
  pending: "Email queued",
  sending: "Email confirmation pending",
  sent: "Email accepted for delivery",
  uncertain: "Email delivery unconfirmed",
  cancelled: "Email cancelled",
} as const;
const outcomes = {
  admitted: "Admitted. The invitation email is queued.",
  admitted_before: "Already admitted. Use Send again to queue a new invitation email.",
  resent: "Replacement invitation queued. Its link replaces the previous one.",
  signed_up: "Already signed up. No invitation email was queued.",
} as const;

type Entry = {
  id: number;
  email: string;
  joined_at: string | null;
  state: keyof typeof stateLabels;
  delivery: keyof typeof deliveryLabels | null;
  expired: boolean;
};
type WaitlistPageData = {
  enabled: boolean;
  next_before: number | null;
  entries: Entry[];
};
type ReadStatus = "loading" | "ready" | "failed" | "refused";

function isWaitlistPage(data: unknown): data is WaitlistPageData {
  if (typeof data !== "object" || data === null) return false;
  const page = data as Partial<WaitlistPageData>;
  return typeof page.enabled === "boolean"
    && (page.next_before === null || Number.isSafeInteger(page.next_before))
    && Array.isArray(page.entries)
    && page.entries.every(row => row && Number.isSafeInteger(row.id)
      && typeof row.email === "string"
      && (row.joined_at === null || (typeof row.joined_at === "string" && Number.isFinite(Date.parse(row.joined_at))))
      && Object.hasOwn(stateLabels, row.state)
      && (row.delivery === null || Object.hasOwn(deliveryLabels, row.delivery))
      && typeof row.expired === "boolean");
}

const joinedDate = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium", timeZone: "UTC",
});

function Requests() {
  const { api } = useServices();
  const [before, setBefore] = useState<number | null>(null);
  const [version, reload] = useState(0);
  const [page, setPage] = useState<WaitlistPageData | null>(null);
  const [readStatus, setReadStatus] = useState<ReadStatus>("loading");
  const [notice, setNotice] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    api.request<unknown>("/api/ops/waitlist" + (before ? "?before=" + before : ""), { signal: controller.signal })
      .then(result => {
        if (result.status !== "completed" || !isWaitlistPage(result.data)) throw new Error("Invalid waitlist response");
        if (!controller.signal.aborted) {
          setPage(result.data);
          setReadStatus("ready");
        }
      }).catch(error => {
        if (controller.signal.aborted) return;
        setPage(null);
        setReadStatus(error instanceof ApiRequestError && [401, 403, 404].includes(error.status)
          ? "refused"
          : "failed");
      });
    return () => controller.abort();
  }, [api, before, version]);

  function refresh(cursor = before) {
    setReadStatus("loading");
    setBefore(cursor);
    reload(value => value + 1);
  }

  async function issue(path: string, body: object, fromForm = false) {
    if (inFlight.current || readStatus !== "ready" || !page?.enabled) return;
    inFlight.current = true;
    setBusy(true);
    setNotice("");
    try {
      const result = await api.request<{ outcome: keyof typeof outcomes }>(path, { method: "POST", json: body });
      if (result.status !== "completed" || !Object.hasOwn(outcomes, result.data.outcome)) {
        throw new Error("Invalid invitation response");
      }
      setNotice(outcomes[result.data.outcome]);
      if (fromForm && result.data.outcome !== "signed_up") setEmail("");
    } catch (error) {
      setNotice(isOutcomeUnknown(error)
        ? "The invitation request could not be confirmed. Review the refreshed list before trying again."
        : error instanceof Error ? error.message : "The invitation request was refused.");
    } finally {
      refresh(fromForm ? null : before);
      inFlight.current = false;
      setBusy(false);
    }
  }

  function admit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void issue("/api/ops/waitlist/admit", { email }, true);
  }

  const disabled = busy || readStatus !== "ready";
  const canIssue = !disabled && page?.enabled === true;
  return <div className="sh-foundation-stack max-w-4xl">
    {notice && <p role="status">{notice}</p>}
    {readStatus === "loading" && <p role="status">Loading the waitlist…</p>}
    {readStatus === "refused" && <p role="alert">A waitlist operator account is required.</p>}
    {readStatus === "failed" && <p role="alert">The waitlist could not be loaded. Try refreshing it.</p>}
    {readStatus !== "refused" && (
      <Button variant="secondary" className="justify-self-start" onClick={() => refresh()} disabled={busy || readStatus === "loading"}>Refresh</Button>
    )}
    {page && <>
      <form onSubmit={admit} aria-labelledby="admit-address" className="sh-foundation-card sh-foundation-stack">
        <h2 id="admit-address" className="font-semibold">Admit an address</h2>
        <Field id="admission-email" label="Email address"
          help="Queue an email with a one-time link to sign up with a Google account.">
          {props => <Input {...props} type="text" inputMode="email" value={email} autoComplete="off"
            autoCapitalize="none" spellCheck={false} maxLength={254}
            onChange={event => setEmail(event.target.value)} required disabled={!canIssue} />}
        </Field>
        <Button type="submit" disabled={!canIssue} className="justify-self-start">Admit</Button>
      </form>
      {!page.enabled && <p>Invitation delivery is paused.</p>}
      <h2 className="font-semibold">Requests and invitations</h2>
      {page.entries.length === 0 && <p>No requests or invitations on this page.</p>}
      <ul aria-label="Requests and invitations" className="divide-y divide-[var(--sh-border)]">
        {page.entries.map(entry => <li key={entry.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
          <div className="min-w-0 [overflow-wrap:anywhere]">
            <strong>{entry.email}</strong>
            <p className="sh-field-help">
              {stateLabels[entry.state]} ·{" "}
              {entry.joined_at ? `Joined ${joinedDate.format(new Date(entry.joined_at))} UTC` : "Off-list admission"}
              {entry.delivery && ` · ${deliveryLabels[entry.delivery]}`}
              {entry.expired && " · Link expired"}
            </p>
          </div>
          {entry.state !== "signed_up" && <Button variant={entry.state === "waiting" ? "primary" : "secondary"}
            disabled={!canIssue} onClick={() => void issue(
              `/api/ops/waitlist/${entry.id}/${entry.state === "waiting" ? "admit" : "resend"}`, {},
            )}>
            {entry.state === "waiting" ? "Admit" : "Send again"}
          </Button>}
        </li>)}
      </ul>
      {page.next_before !== null && <Button type="button" disabled={disabled}
        onClick={() => refresh(page.next_before)}>Older requests</Button>}
      {before !== null && <Button type="button" disabled={disabled}
        onClick={() => refresh(null)}>Newest requests</Button>}
    </>}
  </div>;
}

export function WaitlistPage() {
  const snapshot = useSession();
  return <AppShell><section className="sh-container sh-foundation-page">
    <header className="sh-foundation-heading"><h1>Waitlist</h1></header>
    {snapshot.status === "ready" && snapshot.session.signed_in
      ? <Requests key={snapshot.session.user.id} />
      : <p>Sign in with your operator account to review requests. <a href="/signin">Sign in</a></p>}
  </section></AppShell>;
}
