import type { SessionContext, WorkspaceSetup } from "../api/contracts.ts";

/** Where a person stands: signed out, or their workspace's Spotify app status. */
export type SetupState = "signed_out" | "none" | "unchecked" | "broken" | "ok";

export const setupStepPaths = [
  "/setup/1",
  "/setup/2",
  "/setup/3",
  "/setup/4",
] as const;
export const setupProblemPath = "/setup/problem";

/** Where /setup resumes, and where any page a state can't use sends it. */
const resume = {
  none: "/setup/1",
  unchecked: "/setup/4",
  broken: setupProblemPath,
  ok: "/library",
} as const;

const steps = new Set<string>(setupStepPaths);

export function setupState(session: SessionContext): SetupState {
  if (!session.signed_in) return "signed_out";
  return session.setup.spotify_app;
}

/**
 * How many of the workspace's schedules are paused. A schedule runs only while
 * its workspace's Spotify app is ok, so otherwise every enabled one is paused.
 */
export function pausedSchedules(setup: WorkspaceSetup): number {
  return setup.spotify_app === "ok" ? 0 : setup.enabled_schedule_count;
}

type Column = "landing" | "index" | "step" | "problem" | "unknown" | "app";

/** Reads a path as the router matches it: case-insensitive, a trailing slash ignored. */
function column(pathname: string): Column {
  const path = (
    pathname.length > 1 ? pathname.replace(/\/+$/u, "") : pathname
  ).toLowerCase();
  if (path === "/") return "landing";
  if (path === "/setup") return "index";
  if (steps.has(path)) return "step";
  if (path === setupProblemPath) return "problem";
  if (path.startsWith("/setup/")) return "unknown";
  return "app";
}

/**
 * The path a guarded page redirects to, or null when it renders. Signed out,
 * every page renders: the landing at /, the sign-in panel everywhere else.
 * The steps render in every state, so a connected workspace can change its app.
 */
export function resolveSetupRoute(
  state: SetupState,
  pathname: string,
): string | null {
  if (state === "signed_out") return null;
  switch (column(pathname)) {
    case "app":
      return state === "ok" ? null : resume[state];
    case "step":
      return null;
    case "problem":
      return state === "broken" ? null : resume[state];
    default:
      return resume[state];
  }
}
