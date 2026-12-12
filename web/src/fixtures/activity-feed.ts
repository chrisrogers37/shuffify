// The Activity fixture server uses the same recorded execution details as the
// legacy endpoint. Browser scenarios may supply further incident entries.
import type { ActivityContext, FeedEntry } from "../api/contracts.ts";
import {
  displayType,
  eventDescription,
  playlistHref,
  routineHref,
} from "../pages/activity/model.ts";

const stamp = "2026-01-01T12:00:00+00:00";
export function fixtureEntries(context: ActivityContext): FeedEntry[] {
  return [
    ...context.executions.map((run) => ({
      id: 1000 + run.id,
      type: "schedule_run",
      triggered_by: run.triggered_by,
      title: "Routine run",
      description: run.schedule_name || "Routine unavailable",
      occurred_at: run.started_at || stamp,
      state: null,
      href: routineHref(run.schedule_id),
      run,
      activity: null,
      history: [],
    })),
    ...context.activities.map((activity) => ({
      id: activity.id,
      type: activity.activity_type,
      triggered_by: activity.triggered_by,
      title: displayType(activity.activity_type),
      description: eventDescription(activity),
      occurred_at: activity.created_at || stamp,
      state: null,
      href: playlistHref(activity.playlist_id),
      run: null,
      activity,
      history: [],
    })),
  ];
}
export function fixtureFeed(
  path: string,
  entries: FeedEntry[],
  context: ActivityContext,
  limit = 25,
) {
  const url = new URL(path, "https://fixture.invalid");
  const detail = /^\/api\/activity\/feed\/(run\/)?(\d+)$/u.exec(url.pathname);
  const envelope = {
    success: true,
    workspace_id: 1,
    show_spotify_history: true,
    grant_generation: 1,
  };
  if (detail) {
    const entry = entries.find(
      (item) =>
        (detail[1] ? (item.run?.id ?? item.operation_id) : item.id) ===
        Number(detail[2]),
    );
    return { ...envelope, entry: entry ?? null };
  }
  const type = url.searchParams.get("type"),
    state = url.searchParams.get("state"),
    origin = url.searchParams.get("origin");
  const rows = entries.filter(
    (item) => (!type || item.type === type) && (!state || item.state === state) &&
      (!origin || (item.triggered_by ?? "unknown") === origin),
  );
  const cursor = url.searchParams.get("cursor");
  const start = cursor
    ? rows.findIndex((item) => item.id === Number(cursor)) + 1
    : 0;
  const page = rows.slice(start, start + limit);
  return {
    ...envelope,
    entries: page.map((item) => ({ ...item, history: [] })),
    types: [...new Set(entries.map((item) => item.type))].map((value) => ({
      value,
      label: displayType(value),
    })),
    next_cursor: start + limit < rows.length ? String(page.at(-1)?.id) : null,
    ...(!cursor && !type && !state && !origin && { stats: context.stats }),
  };
}
