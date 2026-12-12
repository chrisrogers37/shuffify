import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import type {
  ActivityFeedPage,
  FeedEntry,
  QuickStats,
} from "../../api/contracts";
import { record } from "../../api/guards";
import { ApiRequestError, ProtocolError, retryDeadline } from "../../api/errors";
import { useServices } from "../../auth/SessionProvider";
import { RetainedRestorationTasks } from "../../components/results/OperationRestoration";
import { Button, Select } from "../../components/ui/controls";
import { State } from "../../components/ui/States";
import {
  activityTarget,
  attentionLabels,
  parseFeedDetail,
  parseFeedPage,
  readFeed,
} from "./feed";
import type { useProofReadAuthority } from "../../auth/useProofReadAuthority";
import { SelectedActivityRun } from "./ActivityPage";
import { activityRunSelection } from "./model";
import { FeedRow } from "./FeedRow";
import { WithdrawalActivity } from "./WithdrawalActivity";

function ActivityStats({ stats }: { stats: QuickStats }) {
  return (
    <div
      className="sh-container sh-activity-stats"
      role="group"
      aria-label="Activity totals"
    >
      {[
        [stats.total_shuffles, "Shuffles"],
        [stats.active_schedule_count, "Enabled routines"],
        [stats.total_scheduled_runs, "Routine runs"],
        [stats.total_snapshots, "Snapshots saved"],
      ].map(([value, label]) => (
        <div key={label} className="sh-activity-stat">
          <p className="sh-activity-stat-value">{value}</p>
          <p>{label}</p>
        </div>
      ))}
    </div>
  );
}

function ReadError({ problem, retry }: { problem: Error; retry: () => void }) {
  const alert = useRef<HTMLDivElement>(null);
  const [deadline] = useState(() => retryDeadline(problem, Date.now()) ?? 0);
  const [now, setNow] = useState(Date.now);
  const seconds = Math.max(0, Math.ceil((deadline - now) / 1000));
  useEffect(() => {
    alert.current?.focus();
    if (deadline <= Date.now()) return;
    const timer = setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= deadline) clearInterval(timer);
    }, 250);
    return () => clearInterval(timer);
  }, [deadline]);
  return (
    <div role="alert" ref={alert} tabIndex={-1}>
      <State
        kind="error"
        title="Activity could not be loaded"
        action={
          <Button aria-disabled={seconds > 0} onClick={retry}>
            Try again
          </Button>
        }
      >
        <p>
          {problem instanceof ApiRequestError
            ? problem.message
            : "Please try loading this activity again."}
        </p>
        {seconds > 0 && (
          <p>
            Try again in {seconds} {seconds === 1 ? "second" : "seconds"}.
          </p>
        )}
      </State>
    </div>
  );
}

type FeedProps = { actor: string; workspaceId: number };
function FeedView({
  actor,
  workspaceId,
  type,
  state,
  origin,
  hash,
  grant, connected, recheck, reject,
  onPage,
}: FeedProps & {
  type: string;
  state: string;
  origin: string;
  hash: string;
  grant: string | undefined;
  connected: boolean;
  recheck: () => void;
  reject: () => void;
  onPage: (page: ActivityFeedPage | null, first: boolean) => void;
}) {
  const { api } = useServices();
  const [entries, setEntries] = useState<FeedEntry[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [cursor, setCursor] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState<Error | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState(false);
  const target = activityTarget(hash);
  const selected = target ? entries[0] : undefined;
  async function markReviewed(entryId: number) {
    setReviewing(true);
    setReviewError(false);
    try {
      const result = await api.request<unknown>(`/api/activity/feed/${entryId}/review`, {
        method: "POST",
        json: { workspace_id: workspaceId },
      });
      if (result.status !== "completed" || !record(result.data) ||
          result.data.workspace_id !== workspaceId || result.data.entry_id !== entryId ||
          result.data.state !== "reviewed") {
        throw new ProtocolError("Activity review could not be confirmed.");
      }
      setAttempt((n) => n + 1);
    } catch {
      setReviewError(true);
      setEntries([]);
      onPage(null, true);
      setAttempt((n) => n + 1);
    } finally {
      setReviewing(false);
    }
  }
  const pageScope = useRef<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      const linked = activityTarget(hash);
      const query = new URLSearchParams();
      if (type) query.set("type", type);
      if (state) query.set("state", state);
      if (origin) query.set("origin", origin);
      if (cursor) query.set("cursor", cursor);
      const path = linked
        ? `/${linked.kind === "run" ? "run/" : ""}${linked.id}`
        : query.size
          ? `?${query}`
          : "";
      try {
        const response = await readFeed(
          api,
          "/api/activity/feed" + path,
          controller.signal,
          grant,
        );
        if (controller.signal.aborted) return;
        if (linked) {
          const result = parseFeedDetail(response, linked);
          if (result.workspace_id !== workspaceId || (!connected && result.show_spotify_history)) {
            recheck();
            return;
          }
          const run = result.entry?.run;
          const visible = grant !== undefined || !(run?.starter_timezone || run?.starter_outcome);
          setEntries(result.entry && visible ? [result.entry] : []);
        } else {
          const page = parseFeedPage(response);
          const scope = JSON.stringify([
            page.show_spotify_history,
            page.grant_generation,
          ]);
          if (
            page.workspace_id !== workspaceId || (!connected && page.show_spotify_history) ||
            (cursor && pageScope.current !== scope)
          ) {
            // Drop all loaded pages immediately when the workspace or grant changes.
            recheck();
            return;
          }
          pageScope.current = scope;
          onPage(page, !cursor);
          setEntries((previous) => {
            const ids = new Set(previous.map((item) => item.id));
            return [
              ...previous,
              ...page.entries.filter((item) => !ids.has(item.id) &&
                (grant !== undefined || !(item.run?.starter_timezone || item.run?.starter_outcome))),
            ];
          });
          setNext(page.next_cursor);
        }
        setPending(false);
      } catch (problem) {
        if (controller.signal.aborted) return;
        if (problem instanceof ApiRequestError && problem.error.error_code === "session_changed") {
          reject();
          return;
        }
        // A permission change can occur between reading two pages. Drop prior
        // results before exposing retry, including previously loaded totals.
        setEntries([]);
        setNext(null);
        onPage(null, true);
        if (!(
          linked &&
          problem instanceof ApiRequestError &&
          problem.status === 404
        ))
          setError(
            problem instanceof Error
              ? problem
              : new Error("Activity unavailable"),
          );
        setPending(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [api, grant, connected, recheck, reject, workspaceId, type, state, origin, hash, cursor, attempt, onPage]);

  return (
    <>
      <div className="sh-activity-list">
        {entries.map((entry) => (
          <FeedRow
            key={entry.id}
            entry={entry}
            actor={actor}
            selected={!!target}
          />
        ))}
      </div>
      {selected?.type === "routine_partial" && selected.state === "open" && (
        <div>
          <p>Mark this result reviewed once you have checked the changes. Playlist holds have their own review.</p>
          <Button disabled={reviewing} onClick={() => void markReviewed(selected.id)}>Mark reviewed</Button>
        </div>
      )}
      {reviewError && <p role="alert">Your review could not be confirmed. Check the current status before retrying.</p>}
      {pending && <State kind="loading" title="Loading activity…" />}
      {error && (
        <ReadError
          problem={error}
          retry={() => {
            setPending(true);
            setError(null);
            setCursor("");
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {!pending && !error && entries.length === 0 && (
        <p className="sh-activity-empty">
          {target
            ? "This activity is unavailable."
            : type || state || origin
              ? "No activity matches these filters."
              : "No activity yet."}
        </p>
      )}
      {!target && (
        <p className="sh-caption sh-text-muted" role="status">
          {entries.length} {entries.length === 1 ? "entry" : "entries"} shown
        </p>
      )}
      {next && !error && (
        <Button
          variant="secondary"
          busy={pending}
          onClick={() => {
            setPending(true);
            setCursor(next);
          }}
        >
          Load older activity
        </Button>
      )}
    </>
  );
}

export function WorkspaceFeedPage({
  actor,
  workspaceId,
  connected, authority,
}: FeedProps & { connected: boolean; authority: ReturnType<typeof useProofReadAuthority> }) {
  const { hash, search } = useLocation();
  const selection = activityRunSelection(search);
  const grant = authority.owner?.grant;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (selection === null && !activityTarget(hash)) heading.current?.focus({ preventScroll: true });
  }, [hash, selection]);
  const target = activityTarget(hash);
  const [type, setType] = useState("");
  const [state, setState] = useState("");
  const [origin, setOrigin] = useState("");
  const [types, setTypes] = useState<ActivityFeedPage["types"]>([]);
  const [stats, setStats] = useState<QuickStats>();
  const updatePage = useCallback(
    (page: ActivityFeedPage | null, first: boolean) => {
      if (page) setTypes(page.types);
      if (first || !page?.show_spotify_history) setStats(page?.stats);
    },
    [],
  );
  return (
    <div className="sh-activity-page">
      {connected && <RetainedRestorationTasks />}
      <header className="sh-container sh-activity-header">
        <h1 className="sh-heading" ref={heading} tabIndex={-1}>
          Activity
        </h1>
      </header>
      {selection !== null && (
        connected && grant !== undefined ? (
          <SelectedActivityRun key={selection} selection={selection} actor={actor} signal={authority.signal} grant={grant} />
        ) : <p className="sh-container" role="status">This run is unavailable.</p>
      )}
      {!connected && <WithdrawalActivity />}
      {connected && !target && !type && !state && !origin && stats && (
        <ActivityStats stats={stats} />
      )}
      <section
        className="sh-container sh-activity-section"
        aria-labelledby="activity-timeline-heading"
      >
        <div className="sh-activity-panel">
          <div className="sh-activity-panel-heading">
            <h2 id="activity-timeline-heading" className="sh-routine-title">
              {target ? "Linked activity" : "Workspace timeline"}
            </h2>
            {target ? (
              <Link className="sh-activity-link" to="/activity">
                Back to activity
              </Link>
            ) : (
              <div className="sh-activity-filter">
                <label htmlFor="activity-type">Activity type</label>
                <Select
                  id="activity-type"
                  value={type}
                  onChange={(event) => {
                    setStats(undefined);
                    setType(event.currentTarget.value);
                  }}
                >
                  <option value="">All types</option>
                  {types.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </Select>
                <label htmlFor="activity-origin">Triggered by</label>
                <Select
                  id="activity-origin"
                  value={origin}
                  onChange={(event) => {
                    setStats(undefined);
                    setOrigin(event.currentTarget.value);
                  }}
                >
                  <option value="">All origins</option>
                  <option value="manual">Manual actions</option>
                  <option value="scheduler">Scheduled runs</option>
                  <option value="unknown">Origin unavailable</option>
                </Select>
                <label htmlFor="activity-state">Attention status</label>
                <Select
                  id="activity-state"
                  value={state}
                  onChange={(event) => {
                    setStats(undefined);
                    setState(event.currentTarget.value);
                  }}
                >
                  <option value="">All statuses</option>
                  {Object.entries(attentionLabels).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </Select>
              </div>
            )}
          </div>
          <FeedView
            key={JSON.stringify([hash, type, state, origin])}
            hash={hash}
            grant={grant}
            connected={connected}
            recheck={authority.recheck}
            reject={authority.reject}
            actor={actor}
            workspaceId={workspaceId}
            type={type}
            state={state}
            origin={origin}
            onPage={updatePage}
          />
        </div>
      </section>
    </div>
  );
}
