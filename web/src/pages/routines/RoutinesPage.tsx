import {
  getAdmissionRegistry,
  spotifyResources,
} from "../../operations/admissions";
import type { Admission } from "../../operations/admissions";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { Link, useLocation } from "react-router";
import type {
  JobExecution,
  RoutineRow,
  RoutinesContext,
} from "../../api/contracts";
import { formatNextRun, legacyTimingNote, timingLine } from "./timingDisplay";
import { useServices, useSession } from "../../auth/SessionProvider";
import { useAnnouncer } from "../../a11y/Announcer";
import { Button, Select } from "../../components/ui/controls";
import { State } from "../../components/ui/States";
import { useConfirm } from "../../components/tasks/ConfirmDialog";
import { useTasks, Workspace } from "../../components/tasks/TaskPanel";
import { useNavigationBlocker } from "../../navigation/NavigationGuard";
import { ExecutionDetails } from "../../components/results/ExecutionDetails";
import { getOperationStore } from "../../operations/store";
import { activityRunHref, originLabel, starterStatus } from "../activity/model";
import { createRoutineClient } from "./client";
import {
  labels,
  operationLabel,
  playlistPath,
  listDeepLink,
  matchesReviewedShuffle,
  safeAvailableDetail,
} from "./model";
import type { RunReview } from "./model";
import { OperationView } from "./OperationView";
import { RoutineTargetTask } from "./RoutineTargetTask";
import { StarterOffer } from "./StarterOffer";
import { readStarterSession } from "./starter-client";
import {
  HistoricalOperationRestoration,
  OperationRestoration,
  RetainedRestorationTasks,
} from "../../components/results/OperationRestoration";
import "./routines.css";
const observedRuns = new WeakMap<
  object,
  Map<string, { key: string; operationId: number }>
>();
const isRoutineRun = ({ request }: Admission) =>
  request.feature === "routines" && request.expected.kind === "schedule_run";
const runPath = (row: RoutineRow) => `/api/schedules/${row.schedule_id}/run`;
const matchesRun = (claim: Admission, row: RoutineRow) =>
  isRoutineRun(claim) &&
  claim.request.path === runPath(row) &&
  claim.request.expected.target === row.schedule.target_playlist_id;
const runRecordKey = (actor: string, row: RoutineRow) =>
  JSON.stringify([actor, row.schedule_id, row.schedule.target_playlist_id]);

type ScopedRunReview = { review: RunReview; starterSessionScope: string | undefined };

function RunTask({
  row,
  actor,
}: {
  row: RoutineRow;
  actor: string;
}) {
  const { api } = useServices(),
    session = useSession(),
    client = useMemo(() => createRoutineClient(api), [api]),
    store = getOperationStore(api, actor),
    admissions = getAdmissionRegistry(api, actor, store),
    entries = useSyncExternalStore(store.subscribe, store.getSnapshot),
    claims = useSyncExternalStore(admissions.subscribe, admissions.getSnapshot),
    [reviewed, setReviewed] = useState<ScopedRunReview | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    recordKey = runRecordKey(actor, row),
    [observed, setObserved] = useState(() =>
      observedRuns.get(api)?.get(recordKey),
    ),
    locked = useRef(false),
    requestKey = useRef<string | null>(null),
    read = useRef<Promise<ScopedRunReview> | null>(null);
  const review = reviewed?.review;
  const starterShuffle = !!row.registration.starter_timing && row.schedule.job_type === "shuffle";
  let records = observedRuns.get(api);
  if (!records) {
    records = new Map();
    observedRuns.set(api, records);
  }
  const pendingRun = [...claims.values()].find(
    (value) =>
      (value.status === "unknown" || value.status === "submitting") &&
      matchesRun(value, row),
  );
  const unknown = pendingRun?.status === "unknown";
  useEffect(() => {
    if (busy || observed || pendingRun) return;
    let active = true;
    read.current ??= (async () => {
      const starterSessionScope = starterShuffle ? (await readStarterSession(api)).scope ?? undefined : undefined;
      if (starterShuffle && !starterSessionScope) {
        throw new Error("The starter session could not be verified. Check your connection and try again.");
      }
      const context = await client.runReview(row.schedule_id);
      if (starterShuffle && !matchesReviewedShuffle(context, row.schedule_id, row.schedule.target_playlist_id)) {
        throw new Error("This routine changed. Reload Routines before running it.");
      }
      return { review: context, starterSessionScope };
    })();
    void read.current.then(
      (value) => {
        if (active) setReviewed(value);
      },
      (problem) => {
        if (active) setError(problem.message);
      },
    );
    return () => {
      active = false;
    };
  }, [api, busy, client, row.schedule_id, row.schedule.target_playlist_id, observed, pendingRun, starterShuffle]);
  const entry = observed ? entries.get(observed.operationId) : undefined;
  const resources =
    pendingRun?.request.resources ??
    spotifyResources(row.schedule.target_playlist_id, review?.resources ?? []);
  const claim = admissions.conflict(
    resources,
    pendingRun?.request.key,
  );
  const submit = async () => {
    if (
      locked.current ||
      records.has(recordKey) ||
      claim ||
      (pendingRun && !unknown) ||
      session.status !== "ready" ||
      !session.session.signed_in ||
      session.session.user.id !== actor
    )
      return;
    const scope = review?.review_binding.scope;
    if (!unknown && !scope) return;
    locked.current = true;
    setBusy(true);
    setError("");
    const key =
      pendingRun?.request.key ?? (requestKey.current ??= crypto.randomUUID());
    const observe = (operationId: number) => {
      const value = { key, operationId };
      records.set(recordKey, value);
      setObserved(value);
    };
    try {
      const starterSessionScope = unknown && pendingRun.request.starterSessionScope !== undefined
        ? (await readStarterSession(api)).scope ?? undefined
        : reviewed?.starterSessionScope;
      const reply = unknown
        ? await admissions.retry(
            key,
            actor,
            starterSessionScope,
          )
        : await admissions.submit(
            {
              key,
              feature: "routines",
              label: `Run routine #${row.schedule_id} · ${row.schedule.target_playlist_name ?? row.schedule.target_playlist_id}`,
              ...(starterSessionScope ? { starterSessionScope } : {}),
              resources,
              path: runPath(row),
              body: {
                encoding: "json",
                value: {
                  reviewed_scope: scope!,
                  ...(starterSessionScope ? { starter_session_scope: starterSessionScope } : {}),
                },
              },
              expected: {
                kind: "schedule_run",
                target: row.schedule.target_playlist_id,
              },
            },
            actor,
          );
      if (reply.status !== "accepted")
        throw Error("The run response did not identify an accepted operation.");
      observe(reply.operation.id);
      store.accept(reply.operation);
    } catch (problem) {
      const retained = admissions.getSnapshot().get(key);
      if (retained?.operationId) observe(retained.operationId);
      setError(
        problem instanceof Error
          ? problem.message
          : "Run could not be accepted.",
      );
    } finally {
      locked.current = false;
      setBusy(false);
    }
  };
  if (
    session.status !== "ready" ||
    !session.session.signed_in ||
    session.session.user.id !== actor
  )
    return (
      <State kind="error" title="Your account changed">
        Close this review and reopen it for the current account.
      </State>
    );
  return (
    <div className="sh-routine-stack">
      <p>
        {operationLabel(row.schedule.job_type)} · Routine #{row.schedule_id}
      </p>
      {row.registration.starter_timing && row.registration.next_run_at && (
        <p>Next scheduled run {formatNextRun(
          row.registration.next_run_at,
          row.timing.effective_timezone ?? undefined,
        )}</p>
      )}
      {error && (
        <State kind="error" title="The run needs attention">
          {error}
        </State>
      )}
      {!observed && !unknown && review && (
        <>
          <p>
            Review the resources for this exact saved routine. This review
            changes nothing.
          </p>
          <ul>
            {review.resources.map((resource, index) => (
              <li key={index}>
                {resource.resource_name ?? "Playlist name unavailable"} ·{" "}
                {resource.access === "write" ? "May change" : "Read only"}
              </li>
            ))}
          </ul>
        </>
      )}
      {!observed && unknown && (
        <p>
          The request may already be accepted. Checking uses the same request
          key; do not start another run.
        </p>
      )}
      {!observed && (review || pendingRun) && (
        <>
          {claim && (
            <p role="status">
              {claim.request.label} is awaiting reconciliation. Open its
              original review.
            </p>
          )}
          <Button
            busy={busy || pendingRun?.status === "submitting"}
            disabled={!!claim}
            onClick={() => void submit()}
          >
            {unknown || !review
              ? "Check the same run request"
              : "Run reviewed routine"}
          </Button>
        </>
      )}
      {entry?.operation && <OperationView operation={entry.operation} />}
      {entry?.operation && observed && (
        <OperationRestoration
          operation={entry.operation}
          requestKey={observed.key}
          actor={actor}
        />
      )}{" "}
      {entry?.observation === "unavailable" && (
        <>
          <p>
            Observation stopped. The accepted operation may still be running.
          </p>
          <Button variant="secondary" onClick={() => store.observe(entry.id)}>
            Check operation #{entry.id}
          </Button>
        </>
      )}
      {!review && !pendingRun && !entry && !error && (
        <p role="status">Loading run review…</p>
      )}
    </div>
  );
}
export function RoutinesPage() {
  const { api } = useServices(),
    session = useSession(),
    actor =
      session.status === "ready" && session.session.signed_in
        ? session.session.user.id
        : "",
    client = useMemo(() => createRoutineClient(api), [api]),
    store = getOperationStore(api, actor),
    admissions = getAdmissionRegistry(api, actor, store),
    entries = useSyncExternalStore(store.subscribe, store.getSnapshot),
    claims = useSyncExternalStore(admissions.subscribe, admissions.getSnapshot),
    tasks = useTasks(),
    { confirm } = useConfirm(),
    announce = useAnnouncer(),
    location = useLocation();
  const preferredRoutine = useMemo(() => {
    try {
      return listDeepLink(location.search, location.hash);
    } catch {
      // The navigation effect displays the invalid-link message.
      return null;
    }
  }, [location.search, location.hash]);
  const loadedActor = useRef(actor);
  const [context, setContext] = useState<RoutinesContext | null>(null),
    [error, setError] = useState(""),
    [playlist, setPlaylist] = useState(""),
    [kind, setKind] = useState(""),
    [state, setState] = useState(""),
    [createTarget, setCreateTarget] = useState(""),
    [pending, setPending] = useState(new Set<number>()),
    [histories, setHistories] = useState<Record<number, JobExecution[] | null>>(
      {},
    ),
    [openHistory, setOpenHistory] = useState(new Set<number>()),
    [latest, setLatest] = useState<Record<string, unknown>>({});
  const read = useRef<{
      client: typeof client;
      routineId: number | null;
      promise: Promise<RoutinesContext>;
    } | null>(null),
    inflight = useRef(new Set<number>()),
    heading = useRef<HTMLHeadingElement>(null);
  const unknownRuns = [...claims.values()].filter(
    (claim) => claim.status === "unknown" && isRoutineRun(claim),
  );
  useNavigationBlocker(
    "routines-unconfirmed-run",
    !!actor && unknownRuns.length > 0,
    "A run request is unconfirmed. Its original request and result are retained only in this document. Leave this page?",
  );
  async function refresh() {
    try {
      const value = await client.list(preferredRoutine);
      setContext(value);
      setCreateTarget((old) => old || value.playlists[0]?.id || "");
      setHistories({});
      setOpenHistory(new Set());
      setError("");
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : "Routines could not be loaded.",
      );
    }
  }
  useEffect(() => {
    let active = true;
    if (read.current?.client !== client || read.current.routineId !== preferredRoutine)
      read.current = { client, routineId: preferredRoutine, promise: client.list(preferredRoutine) };
    void read.current.promise.then(
      (value) => {
        if (active) {
          setContext(value);
          setCreateTarget((old) => old || value.playlists[0]?.id || "");
          setError("");
        }
      },
      (problem) => {
        if (active) setError(problem.message);
      },
    );
    void client.latest().then(
      (reply) => {
        if (active) setLatest(reply.results);
      },
      () => {},
    );
    return () => {
      active = false;
    };
  }, [client, preferredRoutine]);
  useEffect(() => {
    document.title = "Routines · raccoon.fm";
    heading.current?.focus();
  }, []);
  useEffect(() => {
    if (!context) return;
    try {
      const wanted = listDeepLink(location.search, location.hash);
      if (!wanted) return;
      const row = context.routines.find(
        (value) => value.schedule_id === wanted,
      );
      if (!row) {
        setError("This exact routine is unavailable.");
        return;
      }
      document.getElementById(`routine-${wanted}-title`)?.focus();
      if (new URLSearchParams(location.search).get("view") === "history") {
        setOpenHistory((old) => new Set([...old, wanted]));
        void client.history(wanted).then(
          (values) => setHistories((old) => ({ ...old, [wanted]: values })),
          () => setHistories((old) => ({ ...old, [wanted]: null })),
        );
      }
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [client, context, location.hash, location.search]);
  const rows =
    context?.routines.filter(
      (row) =>
        (!playlist || row.schedule.target_playlist_id === playlist) &&
        (!kind || row.schedule.job_type === kind) &&
        (!state || row.state === state),
    ) ?? [];
  useEffect(() => {
    if (context)
      announce(
        `${rows.length} of ${context.routines.length} routines shown.`,
        `routine-filter-${playlist}-${kind}-${state}-${context.routines.length}`,
      );
  }, [playlist, kind, state, context, rows.length, announce]);
  async function stateAction(row: RoutineRow) {
    if (inflight.current.has(row.schedule_id)) return;
    inflight.current.add(row.schedule_id);
    setPending(new Set(inflight.current));
    try {
      const changed = await client.state(
        row.schedule_id,
        !row.schedule.is_enabled,
        row.schedule_revision,
      );
      if (changed.schedule_id !== row.schedule_id)
        throw Error("The response names a different routine.");
      const proofList = row.starter_progress && !changed.starter_progress
        ? await client.list(row.schedule_id).catch(() => null)
        : null;
      const updated = proofList?.routines.find((item) => item.schedule_id === row.schedule_id) ?? changed;
      setContext((old) =>
        old
          ? {
              ...old,
              routines: old.routines.map((item) =>
                item.schedule_id === row.schedule_id ? updated : item,
              ),
            }
          : old,
      );
      announce(
        `${changed.state_label} routine #${changed.schedule_id}.`,
        crypto.randomUUID(),
      );
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : "The state change could not be confirmed. Reload routines.",
      );
    } finally {
      inflight.current.delete(row.schedule_id);
      setPending(new Set(inflight.current));
    }
  }
  async function remove(row: RoutineRow) {
    if (
      inflight.current.has(row.schedule_id) ||
      !(await confirm({
        title: `Delete routine #${row.schedule_id}?`,
        message:
          "This removes the saved routine. It does not delete the Spotify playlist.",
        confirmLabel: "Delete routine",
        danger: true,
      }))
    )
      return;
    inflight.current.add(row.schedule_id);
    setPending(new Set(inflight.current));
    try {
      await client.remove(row.schedule_id);
      setContext((old) =>
        old
          ? {
              ...old,
              routines: old.routines.filter(
                (item) => item.schedule_id !== row.schedule_id,
              ),
            }
          : old,
      );
      heading.current?.focus();
      announce(`Routine #${row.schedule_id} deleted.`, crypto.randomUUID());
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : "Deletion could not be confirmed. Reload routines.",
      );
    } finally {
      inflight.current.delete(row.schedule_id);
      setPending(new Set(inflight.current));
    }
  }
  async function history(row: RoutineRow) {
    const id = row.schedule_id;
    setOpenHistory((old) => {
      const value = new Set(old);
      value.has(id) ? value.delete(id) : value.add(id);
      return value;
    });
    if (histories[id] !== undefined) return;
    try {
      const values = await client.history(id);
      setHistories((old) => ({ ...old, [id]: values }));
    } catch {
      setHistories((old) => ({ ...old, [id]: null }));
    }
  }
  if (actor !== loadedActor.current)
    return (
      <State kind="error" title="Your account changed">
        <a href="/routines">Reload routines for your current account</a>
      </State>
    );
  return (
    <div className="sh-container sh-routines-page">
      <header className="sh-routine-header">
        <div>
          <p className="sh-eyebrow">Your listening, on a rhythm</p>
          <h1 className="sh-heading" tabIndex={-1} ref={heading}>
            Routines
          </h1>
          <p className="sh-text-muted">
            Exact routines. Shared playlist settings. Every run accounted for.
          </p>
        </div>
        <Button variant="secondary" onClick={() => void refresh()}>
          Reload routines
        </Button>
      </header>
      <Workspace>
        <RetainedRestorationTasks />
        {error && (
          <State kind="error" title="Routines need attention">
            {error}
          </State>
        )}
        {!context && !error ? (
          <State kind="loading" title="Loading routines" />
        ) : (
          context && (
            <>
              <section
                className="sh-routine-create"
                aria-label="Create a routine"
              >
                <div>
                  <label htmlFor="routine-new-playlist">Playlist</label>
                  <Select
                    id="routine-new-playlist"
                    value={createTarget}
                    onChange={(event) =>
                      setCreateTarget(event.currentTarget.value)
                    }
                  >
                    {context.playlists.map((value) => (
                      <option value={value.id} key={value.id}>
                        {value.name}
                      </option>
                    ))}
                  </Select>
                </div>
                {createTarget ? (
                  <Link
                    className="sh-button"
                    to={`${playlistPath(createTarget)}/routines/new?origin=routines`}
                  >
                    Create routine
                  </Link>
                ) : (
                  <Link className="sh-button-secondary" to="/library">
                    Choose a playlist in Library
                  </Link>
                )}
              </section>
              <div className="sh-routine-filters">
                <div>
                  <label htmlFor="routine-playlist-filter">Playlist</label>
                  <Select
                    id="routine-playlist-filter"
                    value={playlist}
                    onChange={(event) => setPlaylist(event.currentTarget.value)}
                  >
                    <option value="">All playlists</option>
                    {context.playlists.map((value) => (
                      <option value={value.id} key={value.id}>
                        {value.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <label htmlFor="routine-type-filter">Operation</label>
                  <Select
                    id="routine-type-filter"
                    value={kind}
                    onChange={(event) => setKind(event.currentTarget.value)}
                  >
                    <option value="">All operations</option>
                    {Object.entries(labels).map(([value, label]) => (
                      <option value={value} key={value}>
                        {label}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <label htmlFor="routine-state-filter">State</label>
                  <Select
                    id="routine-state-filter"
                    value={state}
                    onChange={(event) => setState(event.currentTarget.value)}
                  >
                    <option value="">All states</option>
                    <option value="active">Active</option>
                    <option value="paused">Paused</option>
                    <option value="workspace_paused">Workspace paused</option>
                    <option value="needs_attention">Needs attention</option>
                  </Select>
                </div>
              </div>
              <p className="sh-caption sh-text-muted">
                {rows.length} of {context.routines.length} routines shown
              </p>
              {!rows.length && (
                <State
                  kind="empty"
                  title={
                    context.routines.length
                      ? "No routines match these filters"
                      : "No routines yet"
                  }
                >
                  {!context.routines.length ? (
                    <StarterOffer surface="routines" fallback="Choose a playlist to create your first routine." />
                  ) : "Change the filters to see more routines."}
                </State>
              )}
              <div className="sh-routine-list">
                {rows.map((row) => {
                  const starterTiming = row.registration.starter_timing;
                  const starterProgress = row.starter_progress;
                  const nextRun = row.registration.next_run_at;
                  const zone = starterTiming ? row.timing.effective_timezone ?? undefined : undefined;
                  const bound = Boolean(row.schedule.target_playlist_id),
                    current = [...entries.values()]
                      .filter((value) =>
                        value.operation?.targets.includes(
                          row.schedule.target_playlist_id,
                        ),
                      )
                      .sort((a, b) => b.id - a.id)[0],
                    restoredCurrent =
                      current &&
                      [...claims.values()].some(
                        (entry) =>
                          entry.operationId === current.id &&
                          entry.resolution?.kind === "restored" &&
                          Number.isSafeInteger(entry.resolution.operationId) &&
                          entry.resolution.operationId > 0,
                      ),
                    blocked =
                      current?.operation &&
                      !restoredCurrent &&
                      [
                        "queued",
                        "running",
                        "compensating",
                        "needs_attention",
                      ].includes(current.operation.state),
                    ownUnknown = unknownRuns.find((claim) =>
                      matchesRun(claim, row),
                    ),
                    sharedClaim = admissions.conflict(
                      ownUnknown?.request.resources ??
                        spotifyResources(row.schedule.target_playlist_id),
                      ownUnknown?.request.key,
                    ),
                    uncertain = unknownRuns.some(
                      (claim) =>
                        claim.request.expected.target === row.schedule.target_playlist_id,
                    ),
                    latestRecord = latest[String(row.schedule_id)],
                    description = `routine-${row.schedule_id}-title`;
                  return (
                    <article
                      className="sh-routine-card"
                      id={`routine-${row.schedule_id}`}
                      key={row.schedule_id}
                    >
                      <div className="sh-routine-card-heading">
                        <h2
                          className="sh-routine-title"
                          id={description}
                          tabIndex={-1}
                        >
                          {bound
                            ? row.schedule.target_playlist_name ?? "Playlist name unavailable"
                            : "No playlist selected"}
                        </h2>
                        <span className="sh-badge">{row.state_label}</span>
                      </div>
                      <p>
                        {operationLabel(row.definition.job_type)} · Routine #
                        {row.schedule_id}
                      </p>
                      <p className="sh-text-muted">{timingLine(row.timing)}</p>
                      {row.timing.legacy && (
                        <p>{legacyTimingNote(row.timing)}</p>
                      )}
                      {row.state === "workspace_paused" ? (
                        <p className="sh-caption">
                          Enabled for when the workspace resumes.{" "}
                          <Link to="/settings">Workspace settings</Link>
                        </p>
                      ) : bound && (!starterProgress || nextRun || row.state === "paused") && (
                        <p className="sh-caption">
                          Next run:{" "}
                          {row.state === "paused" ? "Paused"
                            : nextRun ? formatNextRun(nextRun, zone)
                            : starterTiming?.state === "due" ? "Catching up"
                            : starterTiming?.state === "pending" ? "Waiting for scheduler registration"
                            : "Unavailable"}
                        </p>
                      )}
                      {row.state !== "paused" && row.state !== "workspace_paused" && starterTiming?.state === "missed" && (
                        <p className="sh-caption">
                          A scheduled run was missed{starterTiming.scheduled_for
                            ? ` (${formatNextRun(starterTiming.scheduled_for, zone)})` : ""}.
                        </p>
                      )}
                      {starterProgress ? (
                        <p>
                          {starterStatus(starterProgress.state, starterProgress.changed_positions)}
                          {starterProgress.execution_id !== null && (
                            <>{" "}<Link className="sh-routine-proof-link" to={activityRunHref(starterProgress.execution_id)}>
                              View scheduled run #{starterProgress.execution_id}
                            </Link></>
                          )}
                        </p>
                      ) : starterTiming ? (
                        <p>
                          {row.schedule_id === preferredRoutine ? starterStatus("unavailable") : (
                            <Link
                              className="sh-routine-proof-link"
                              to={`/routines?routine_id=${row.schedule_id}`}
                              aria-describedby={description}
                            >
                              Check scheduled result
                            </Link>
                          )}
                        </p>
                      ) : latestRecord === null ? (
                        <p>Never run.</p>
                      ) : latestRecord && typeof latestRecord === "object" ? (
                        <p>
                          Last run:{" "}
                          {"status" in latestRecord
                            ? String(latestRecord.status)
                            : "Status unavailable"}
                        </p>
                      ) : (
                        <p>Latest result unavailable.</p>
                      )}
                      {uncertain && (
                        <p className="sh-routine-warning">
                          A run request for this playlist is unconfirmed. Check
                          that exact request before editing, deleting or
                          starting another run.
                        </p>
                      )}
                      {blocked && (
                        <p className="sh-routine-warning">
                          Operation #{current.id}{" "}
                          {current.operation?.state.replaceAll("_", " ")}. Run,
                          edit and delete require its result to be resolved.
                          Pause and Resume remain available.
                        </p>
                      )}
                      <div className="sh-routine-actions">
                        {!bound ? (
                          <Button
                            variant="secondary"
                            aria-describedby={description}
                            onClick={(event) => {
                              const saveStatus = { current: "idle" } as {
                                current: "idle" | "saving" | "unknown";
                              };
                              void tasks.openTask({
                                id: `target-${row.schedule_id}`,
                                title: `Choose a playlist for routine #${row.schedule_id}`,
                                trigger: event.currentTarget,
                                fallback: heading.current,
                                beforeClose: () => {
                                  if (saveStatus.current === "unknown")
                                    return confirm({
                                      title: "Leave this routine?",
                                      message: "The playlist save may already be accepted. Reload routines to check.",
                                      confirmLabel: "Leave routine",
                                    });
                                  return saveStatus.current !== "saving";
                                },
                                content: (
                                  <RoutineTargetTask
                                    row={row}
                                    playlists={context.playlists}
                                    client={client}
                                    actor={actor}
                                    saveStatus={saveStatus}
                                    onSaved={refresh}
                                  />
                                ),
                              });
                            }}
                          >
                            Edit this routine
                          </Button>
                        ) : !blocked && !uncertain ? (
                          <Link
                            aria-describedby={description}
                            className="sh-button-secondary"
                            to={`${playlistPath(row.schedule.target_playlist_id)}/routines/new?schedule_id=${row.schedule_id}&origin=routines`}
                          >
                            Edit this routine
                          </Link>
                        ) : (
                          <Button
                            variant="secondary"
                            disabled
                            aria-describedby={description}
                          >
                            Edit this routine
                          </Button>
                        )}
                        <Button
                          variant="secondary"
                          aria-describedby={description}
                          busy={pending.has(row.schedule_id)}
                          disabled={!bound}
                          onClick={() => void stateAction(row)}
                        >
                          {row.schedule.is_enabled ? "Pause" : "Resume"}
                        </Button>
                        {sharedClaim && (
                          <p role="status">
                            {sharedClaim.request.label} is awaiting
                            reconciliation. Open its original review.
                          </p>
                        )}
                        <Button
                          variant="secondary"
                          aria-describedby={description}
                          disabled={
                            !bound ||
                            !!blocked ||
                            (!!uncertain && !ownUnknown) ||
                            !!sharedClaim
                          }
                          onClick={(event) => {
                            const records = observedRuns.get(api);
                            const recordKey = runRecordKey(actor, row);
                            const remembered = records?.get(recordKey);
                            if (
                              remembered?.operationId &&
                              entries.get(remembered.operationId)
                                ?.observation === "settled"
                            )
                              records?.delete(recordKey);
                            void tasks.openTask({
                              id: `run-${row.schedule_id}`,
                              title: `Run routine #${row.schedule_id}`,
                              trigger: event.currentTarget,
                              fallback: heading.current,
                              content: <RunTask row={row} actor={actor} />,
                            });
                          }}
                        >
                          {ownUnknown
                            ? "Check run request"
                            : starterTiming && row.schedule.job_type === "shuffle"
                              ? "Shuffle now"
                              : "Run now"}
                        </Button>
                        <Button
                          variant="secondary"
                          aria-describedby={description}
                          aria-expanded={openHistory.has(row.schedule_id)}
                          aria-controls={`routine-${row.schedule_id}-history`}
                          onClick={() => void history(row)}
                        >
                          History
                        </Button>
                        <Button
                          variant="danger"
                          aria-describedby={description}
                          disabled={!!blocked || !!uncertain}
                          busy={pending.has(row.schedule_id)}
                          onClick={() => void remove(row)}
                        >
                          Delete routine
                        </Button>
                      </div>
                      {current?.operation && (
                        <>
                          <OperationView operation={current.operation} />
                          {[
                            ...getAdmissionRegistry(api, actor, store)
                              .getSnapshot()
                              .values(),
                          ]
                            .filter(
                              (a) =>
                                a.relation === "original" &&
                                a.operationId === current.id,
                            )
                            .slice(0, 1)
                            .map((a) => (
                              <OperationRestoration
                                key={a.request.key}
                                operation={current.operation!}
                                requestKey={a.request.key}
                                actor={actor}
                              />
                            ))}
                        </>
                      )}
                      <div
                        id={`routine-${row.schedule_id}-history`}
                        hidden={!openHistory.has(row.schedule_id)}
                      >
                        {histories[row.schedule_id] === undefined ? (
                          <p role="status">Loading recent history…</p>
                        ) : histories[row.schedule_id] === null ? (
                          <p>
                            History unavailable. Close and reload routines to
                            try again.
                          </p>
                        ) : histories[row.schedule_id]?.length === 0 ? (
                          <p>No executions yet.</p>
                        ) : (
                          histories[row.schedule_id]?.map((run) => {
                            const detail = safeAvailableDetail(
                                run.result_detail,
                                run.id,
                              ),
                              origin =
                                "triggered_by" in run ? run.triggered_by : null;
                            return (
                              <section
                                className="sh-routine-history-row"
                                key={run.id}
                              >
                                <h3>
                                  Run #{run.id} · {run.status}
                                </h3>
                                <p>
                                  {originLabel(
                                    origin === "manual" ||
                                      origin === "scheduler"
                                      ? origin
                                      : null,
                                  )}
                                </p>
                                {run.scheduled_skip ? (
                                  <p>
                                    {run.scheduled_skip.reason} Scheduled for{" "}
                                    <time dateTime={run.scheduled_skip.scheduled_for}>
                                      {new Date(run.scheduled_skip.scheduled_for).toLocaleString()}
                                    </time>
                                  </p>
                                ) : detail ? (
                                  <ExecutionDetails detail={detail} />
                                ) : (
                                  <p>
                                    Step details unavailable. No verified result
                                    is inferred.
                                  </p>
                                )}
                                <HistoricalOperationRestoration
                                  operationId={run.id}
                                  actor={actor}
                                />
                              </section>
                            );
                          })
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            </>
          )
        )}
      </Workspace>
    </div>
  );
}
