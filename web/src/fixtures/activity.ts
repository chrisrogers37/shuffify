import initial from "../../fixtures/activity/initial.json" with { type: "json" };
import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import signedOut from "../../fixtures/valid/session-signed-out.json" with { type: "json" };
import { parseActivityContext } from "../pages/activity/model.ts";
import { fixtureEntries, fixtureFeed } from "./activity-feed.ts";
const seed = parseActivityContext(initial);
const compactedRun = {
  ...seed.executions[5]!,
  id: 34,
  schedule_id: null,
  job_type: "shuffle",
  triggered_by: "scheduler",
  schedule_name: "Captured morning playlist",
  starter_timezone: "America/Los_Angeles",
  starter_outcome_version: 1,
  starter_outcome: "verified",
  starter_changed_positions: 4,
  result_detail: { detail_status: "unavailable", version: null, steps: null },
} as const;
export const activityScenarios = [
  "activity-empty",
  "activity-failure",
  "activity-rate-limit",
  "activity-auth-loss",
  "activity-large",
] as const;
const json = (body: unknown, status = 200, headers: HeadersInit = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
export function createActivityFixtures(scenario: string) {
  let calls = 0,
    signed = true;
  const context = structuredClone(seed);
  if (scenario === "activity-empty") {
    context.activities = [];
    context.executions = [];
    context.stats = {
      total_shuffles: 0,
      total_scheduled_runs: 0,
      total_snapshots: 0,
      active_schedule_count: 0,
    };
  }
  if (scenario === "activity-large" || scenario === "starter-proof") {
    context.stats.total_scheduled_runs = 24;
    context.activities = Array.from({ length: 100 }, (_, i) => ({
      ...structuredClone(seed.activities[i % seed.activities.length]!),
      id: i + 1,
    }));
    context.executions = Array.from({ length: 20 }, (_, i) => {
      const run = structuredClone(seed.executions[i % seed.executions.length]!);
      const id = i + 1;
      if (
        run.result_detail.detail_status === "available" &&
        run.result_detail.execution_id === run.id
      )
        run.result_detail.execution_id = id;
      return { ...run, id };
    });
  }
  const entries = fixtureEntries(context);
  return async (path: string, method: string): Promise<Response | null> => {
    if (
      path === "/api/session" &&
      method === "GET" &&
      scenario === "activity-auth-loss"
    )
      return json(signed ? signedIn : signedOut);
    const url = new URL(path, "https://fixture.invalid");
    const feed = /^\/api\/activity\/feed(?:[/?]|$)/u.test(path);
    if (!feed && url.pathname !== "/api/activity") return null;
    if (method !== "GET")
      return json(
        {
          success: false,
          error_code: "method_not_allowed",
          category: "error",
          message: "Activity is read-only.",
        },
        405,
      );
    if (url.searchParams.has("execution_id")) {
      const id = Number(url.searchParams.get("execution_id"));
      const execution = id === compactedRun.id ? compactedRun
        : id === 35 ? {
            ...compactedRun, id, status: "skipped", starter_outcome: "skipped", starter_changed_positions: null,
            scheduled_skip: { scheduled_for: compactedRun.started_at, reason: "The scheduler missed the time window for this run." },
          }
        : id === 36 ? { ...compactedRun, id, starter_outcome: "unchanged", starter_changed_positions: null }
        : id === 37 ? {
            ...compactedRun, id, starter_outcome_version: undefined, starter_outcome: undefined,
            starter_changed_positions: undefined,
          }
        : context.executions.find((run) => run.id === id) ?? null;
      return json({ success: true, execution });
    }
    calls++;
    if (
      calls === 1 &&
      [
        "activity-failure",
        "activity-rate-limit",
        "activity-auth-loss",
      ].includes(scenario)
    ) {
      const limited = scenario === "activity-rate-limit",
        unauthorized = scenario === "activity-auth-loss";
      if (unauthorized) signed = false;
      return json(
        {
          success: false,
          error_code: limited
            ? "rate_limited"
            : unauthorized
              ? "authentication_required"
              : "activity_unavailable",
          category: "error",
          message: limited
            ? "Wait before loading activity."
            : unauthorized
              ? "Your session ended."
              : "Activity is temporarily unavailable.",
          ...(limited ? { retry_after: 2 } : {}),
        },
        limited ? 429 : unauthorized ? 401 : 503,
        limited ? { "Retry-After": "1" } : {},
      );
    }
    return json(feed ? fixtureFeed(path, entries, context) : context);
  };
}
