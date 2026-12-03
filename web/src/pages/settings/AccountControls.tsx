import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useServices, useSession } from "../../auth/SessionProvider";
import { useConfirm } from "../../components/tasks/ConfirmDialog";
import { Button } from "../../components/ui/controls";
import { changeAccount, readAccount } from "./account";
import type { AccountAction, AccountStatus } from "./account";

const actionLabels = {
  pause: "Pause new work",
  resume: "Resume new work",
  disconnect: "Disconnect Spotify",
  close: "Close account",
  restore: "Undo account closure",
};

export function AccountControls({ onStatus }: { onStatus: (value: AccountStatus) => void }) {
  const { api, session } = useServices();
  const snapshot = useSession();
  const { confirm } = useConfirm();
  const [account, setAccount] = useState<AccountStatus | null>(null);
  const [error, setError] = useState("");
  const [action, setAction] = useState<AccountAction | null>(null);
  const [revision, setRevision] = useState(0);
  const [now, setNow] = useState(Date.now);
  const writing = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    void readAccount(api, controller.signal).then((value) => {
      if (controller.signal.aborted) return;
      setAccount(value);
      onStatus(value);
    }, () => {
      if (!controller.signal.aborted) setError("Account status could not be loaded.");
    });
    return () => controller.abort();
  }, [api, onStatus, revision]);

  useEffect(() => {
    if (!account?.purge_at || account.state !== "closed") return;
    const deadline = Date.parse(account.purge_at);
    const timer = window.setTimeout(() => setNow(Date.now()), Math.max(0, deadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [account]);

  async function run(next: AccountAction) {
    if (writing.current || !account) return;
    writing.current = true;
    try {
      if (next === "close" && !await confirm({
        title: "Close your Raccoon account?",
        message: "This stops new work and disconnects Spotify when account closure finishes. Once it closes, you’ll have 14 days to undo it in Settings.",
        confirmLabel: "Close account",
        danger: true,
      })) return;
      setAction(next);
      setError("");
      try {
        const value = await changeAccount(api, next);
        setAccount(value);
        onStatus(value);
        setNow(Date.now());
        await session.revalidate();
      } catch {
        setAccount(null);
        setError("The change could not be confirmed. Check your account status before trying again.");
      }
    } finally {
      writing.current = false;
      setAction(null);
    }
  }

  const setup = snapshot.status === "ready" && snapshot.session.signed_in ? snapshot.session.setup : null;
  function refresh() {
    setError("");
    setRevision((value) => value + 1);
  }
  function control(next: AccountAction, danger = false) {
    return <Button variant={danger ? "danger" : "secondary"} busy={action === next}
      aria-disabled={action !== null} onClick={() => void run(next)}>{actionLabels[next]}</Button>;
  }
  const deadline = account?.purge_at;
  const canRestore = !!deadline && Date.parse(deadline) > now;

  return (
    <div className="sh-account-controls" aria-busy={action !== null}>
      {error && <p className="sh-field-error" role="alert">{error}</p>}
      {!account ? (
        error ? <Button variant="secondary" onClick={refresh}>Check account status</Button>
          : <p role="status">Loading account status…</p>
      ) : account.state === "active" ? (
        <>
          <div>
            <p role="status">{account.paused ? "New work is paused." : "New work is enabled."}</p>
            {account.connected && control(account.paused ? "resume" : "pause")}
          </div>
          <div>
            {account.connected ? control("disconnect") : (
              <>
                <p role="status">Spotify is disconnected.</p>
                {account.reconnect_ready === false ? (
                  <>
                    <p className="sh-field-help">You can reconnect after Raccoon finishes removing data from your previous Spotify connection.</p>
                    <Button variant="secondary" onClick={refresh}>Check account status</Button>
                  </>
                ) : setup?.spotify_app === "none" && !setup.spotify_app_pending ? (
                  <Link className="sh-button-secondary" to="/setup/3">Set up Spotify</Link>
                ) : (
                  <a className="sh-button-secondary" href="/spotify/connect">Reconnect Spotify</a>
                )}
              </>
            )}
          </div>
          <div>{control("close", true)}</div>
        </>
      ) : account.state === "closing" ? (
        <>
          <p role="status">Account closure is pending. The undo deadline will appear here once closure finishes.</p>
          <Button variant="secondary" onClick={refresh}>Check account status</Button>
        </>
      ) : (
        <>
          <p role="status">Your account is closed.</p>
          {deadline && <p>Undo deadline <time dateTime={deadline}>{deadline.replace("T", " ").replace(/(?:Z|\+00:00)$/u, " UTC")}</time>.</p>}
          {canRestore && account.state === "closed" ? (
            <>
              {control("restore")}
              <p className="sh-field-help">After undoing closure, reconnect Spotify and choose which routines to enable.</p>
            </>
          ) : <p>The deadline to undo closure has passed.</p>}
        </>
      )}
    </div>
  );
}
