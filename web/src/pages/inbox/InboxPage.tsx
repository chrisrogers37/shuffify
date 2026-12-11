import { useLayoutEffect, useRef, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router";
import {
  isConnected,
  useServices,
  useSession,
} from "../../auth/SessionProvider";
import { State } from "../../components/ui/States";
import { Button } from "../../components/ui/controls";
import { useClock } from "../library/hooks";
import type { InboxDestination } from "./client";
import "./inbox.css";

const addedTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

function Destination({ destination }: { destination: InboxDestination }) {
  const { target_playlist_id, target_playlist_name, pending_count, tracks } =
    destination;
  return (
    <section className="sh-foundation-card sh-inbox-destination">
      <header>
        <div>
          <h2>{target_playlist_name}</h2>
          <p>
            {pending_count} pending {pending_count === 1 ? "track" : "tracks"}
          </p>
        </div>
        <Link
          className="sh-button-secondary"
          to={`/workshop/${encodeURIComponent(target_playlist_id)}?tool=inbox`}
          aria-label={`Review in Workshop · ${target_playlist_name}`}
        >
          Review in Workshop
        </Link>
      </header>
      <ul aria-label="Newest pending tracks">
        {tracks.map((track) => (
          <li key={track.id}>
            <strong>{track.track_name}</strong>
            <span>{track.track_artists?.trim() || "Artist unavailable"}</span>
            <span className="sh-caption sh-text-muted">
              From {track.source_name?.trim() || "Unknown source"} · Added{" "}
              <time dateTime={track.created_at}>
                {addedTime.format(new Date(track.created_at))}
              </time>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function InboxPage() {
  const { inbox } = useServices();
  const connected = isConnected(useSession());
  const entry = useLocation().key;
  const heading = useRef<HTMLHeadingElement>(null);
  const generation = useSyncExternalStore(
    inbox.subscribe,
    inbox.getScopeGeneration,
    inbox.getScopeGeneration,
  );
  const { after, data, error, retryUntil } = useSyncExternalStore(
    inbox.subscribe,
    inbox.getSnapshot,
    inbox.getSnapshot,
  );
  const now = useClock(retryUntil);
  const seconds = Math.max(0, Math.ceil((retryUntil - now) / 1000));
  useLayoutEffect(() => {
    if (!connected) return;
    const enter = () => {
      void inbox.read();
    };
    const visible = () => {
      if (document.visibilityState === "visible") enter();
    };
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) enter();
    };
    enter();
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("pageshow", restored);
    return () => {
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("pageshow", restored);
      inbox.leave();
    };
  }, [inbox, connected, entry, generation]);

  function changePage(cursor: string | null) {
    heading.current?.focus();
    void inbox.read(cursor);
  }
  if (!connected) return null;
  return (
    <div className="sh-container sh-foundation-page sh-inbox-page">
      <header className="sh-foundation-heading">
        <h1 className="sh-heading" tabIndex={-1} ref={heading}>
          New finds
        </h1>
        <div className="sh-inbox-actions">
          <Link className="sh-button-secondary" to="/library">
            Back to Library
          </Link>
          {!error && (
            <Button
              variant="secondary"
              busy={!data}
              onClick={() => void inbox.read(after)}
            >
              Refresh
            </Button>
          )}
        </div>
      </header>
      {!data && !error && <State kind="loading" title="Loading new finds…" />}
      {error && (
        <div role="alert">
          <State
            kind={data ? "partial" : "error"}
            title={data ? "Showing stale results" : "New finds unavailable"}
            action={
              <Button
                aria-disabled={seconds > 0}
                onClick={() => changePage(after)}
              >
                Retry
              </Button>
            }
          >
            <p>{error}</p>
            {seconds > 0 && (
              <p aria-live="off">
                Try again in {seconds} {seconds === 1 ? "second" : "seconds"}.
              </p>
            )}
          </State>
        </div>
      )}
      {data && (
        <div className="sh-foundation-stack">
          {!data.destinations.length &&
            (error ? (
              <p>The last check found no pending finds.</p>
            ) : (
              <State kind="empty" title="No pending finds" />
            ))}
          {data.destinations.map((destination) => (
            <Destination
              key={destination.target_playlist_id}
              destination={destination}
            />
          ))}
        </div>
      )}
      {(after !== null || data?.next_cursor) && (
        <nav className="sh-inbox-actions" aria-label="Destination pages">
          {after !== null && (
            <Button
              variant="secondary"
              aria-disabled={seconds > 0}
              onClick={() => changePage(null)}
            >
              First page
            </Button>
          )}
          {data?.next_cursor && (
            <Button
              variant="secondary"
              aria-disabled={seconds > 0}
              onClick={() => changePage(data.next_cursor)}
            >
              Next page
            </Button>
          )}
        </nav>
      )}
    </div>
  );
}
