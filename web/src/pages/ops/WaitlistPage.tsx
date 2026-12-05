import { useEffect, useState } from "react";
import { useServices, useSession } from "../../auth/SessionProvider";
import { AppShell } from "../../shell/Shell";
import { Button } from "../../components/ui/controls";

interface WaitlistPageData {
  enabled: boolean;
  next_before: number | null;
  entries: { id: number; email: string; state: string; delivery: string | null }[];
}

function Requests() {
  const { api } = useServices();
  const [before, setBefore] = useState<number | null>(null);
  const [version, reload] = useState(0);
  const [page, setPage] = useState<WaitlistPageData | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    api.request<WaitlistPageData>("/api/ops/waitlist" + (before ? "?before=" + before : ""), { signal: controller.signal })
      .then(result => {
        if (!controller.signal.aborted && result.status === "completed") setPage(result.data);
      }).catch(() => {
        if (!controller.signal.aborted) setNotice("Could not load requests. A waitlist operator account is required.");
      });
    return () => controller.abort();
  }, [api, before, version]);

  async function issue(id: number, action: "admit" | "resend") {
    setBusy(true);
    setNotice("");
    try {
      await api.request(`/api/ops/waitlist/${id}/${action}`, { method: "POST", json: {} });
      setNotice("Invitation queued for delivery.");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not queue the invitation.");
    } finally {
      setBusy(false);
      reload(v => v + 1);
    }
  }

  return <>
    <p role="status">{notice}</p>
    <Button onClick={() => { setNotice(""); reload(v => v + 1); }}>Refresh</Button>
    {page && <>
      {!page.enabled && <p>Invitation delivery is paused.</p>}
      {page.entries.length === 0 && <p>No waitlist requests on this page.</p>}
      <ul>{page.entries.map(entry => <li key={entry.id}>
        <strong>{entry.email}</strong> · {entry.state}{entry.delivery && ` · ${entry.delivery}`}{" "}
        {entry.state !== "redeemed" && <Button disabled={busy || !page.enabled}
          onClick={() => void issue(entry.id, entry.state === "waiting" ? "admit" : "resend")}>
          {entry.state === "waiting" ? "Admit" : "Resend invitation"}
        </Button>}
      </li>)}</ul>
      {page.next_before !== null && <Button onClick={() => setBefore(page.next_before)}>Older requests</Button>}
      {before !== null && <Button onClick={() => setBefore(null)}>Newest requests</Button>}
    </>}
  </>;
}

export function WaitlistPage() {
  const snapshot = useSession();
  return <AppShell><section className="sh-container sh-foundation-page">
    <h1>Waitlist requests</h1>
    {snapshot.status === "ready" && snapshot.session.signed_in
      ? <Requests key={snapshot.session.user.id} />
      : <p>Sign in with your operator account to review requests. <a href="/#access">Sign in</a></p>}
  </section></AppShell>;
}
