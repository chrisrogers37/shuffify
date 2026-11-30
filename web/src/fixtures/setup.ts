import signedIn from "../../fixtures/valid/session-signed-in.json" with { type: "json" };
import type {
  BrokenReason,
  ConnectNoticeCode,
  SessionSetup,
} from "../api/contracts";
export const setupScenarios = [
  "setup-none",
  "setup-unchecked",
  "setup-replacing",
  "setup-ok",
  "setup-unnamed",
  "setup-broken-app-rejected",
  "setup-broken-app-rejected-paused",
  "setup-broken-access-revoked",
  "setup-broken-access-revoked-paused",
  "setup-broken-user-not-allowed",
  "setup-broken-user-not-allowed-paused",
  "setup-problem-notice",
  "setup-notice-access-denied",
  "setup-notice-invalid-state",
  "setup-notice-missing-code",
  "setup-notice-oauth-failed",
  "setup-notice-spotify-user-not-allowed",
  "setup-notice-spotify-app-rejected",
  "setup-notice-wrong-spotify-account",
  "setup-notice-wrong-spotify-account-unnamed",
  "setup-notice-spotify-account-in-use-elsewhere",
  "setup-notice-spotify-error",
  "setup-notice-authentication-failed",
  "setup-save-invalid",
  "setup-save-in-use",
  "setup-save-rate-limit",
  "setup-save-unavailable",
] as const;
export type SetupScenario = (typeof setupScenarios)[number];
/** The client ID the setup fixtures treat as the person's app. */
export const fixtureClientId = "0123456789abcdef0123456789abcdef";
const json = (body: unknown, status = 200, headers: HeadersInit = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
const failure = (message: string, code: string, retryable: boolean) => ({
  success: false,
  error_code: code,
  message,
  category: "error",
  retryable,
});
const base: SessionSetup = {
  spotify_app: "none",
  spotify_connected: false,
  redirect_url: "https://app.example.invalid/spotify/callback",
  connect_notice: null,
  broken_reason: null,
  paused_schedules: 0,
  spotify_display_name: null,
};
const broken = (reason: BrokenReason, paused: number): SessionSetup => ({
  ...base,
  spotify_app: "broken",
  broken_reason: reason,
  paused_schedules: paused,
  spotify_display_name: "Alice's Spotify",
});
const notice = (code: ConnectNoticeCode, named = true): SessionSetup => ({
  ...base,
  spotify_app: "unchecked",
  connect_notice: code,
  spotify_display_name: named ? "Alice's Spotify" : null,
});
function initial(scenario: SetupScenario): SessionSetup {
  switch (scenario) {
    case "setup-none":
    case "setup-unnamed":
    case "setup-save-invalid":
    case "setup-save-in-use":
    case "setup-save-rate-limit":
    case "setup-save-unavailable":
      return base;
    case "setup-unchecked":
      return { ...base, spotify_app: "unchecked" };
    case "setup-replacing":
      return {
        ...base,
        spotify_app: "unchecked",
        paused_schedules: 3,
        spotify_display_name: "Alice's Spotify",
      };
    case "setup-ok":
      return {
        ...base,
        spotify_app: "ok",
        spotify_connected: true,
        spotify_display_name: "Alice's Spotify",
      };
    case "setup-broken-app-rejected":
      return broken("app_rejected", 0);
    case "setup-broken-app-rejected-paused":
      return broken("app_rejected", 2);
    case "setup-broken-access-revoked":
      return broken("access_revoked", 0);
    case "setup-broken-access-revoked-paused":
      return broken("access_revoked", 1);
    case "setup-broken-user-not-allowed":
      return broken("user_not_allowed", 0);
    case "setup-broken-user-not-allowed-paused":
      return broken("user_not_allowed", 4);
    case "setup-problem-notice":
      return {
        ...broken("user_not_allowed", 2),
        connect_notice: "spotify_user_not_allowed",
      };
    case "setup-notice-access-denied":
      return notice("access_denied");
    case "setup-notice-invalid-state":
      return notice("invalid_state");
    case "setup-notice-missing-code":
      return notice("missing_code");
    case "setup-notice-oauth-failed":
      return notice("oauth_failed");
    case "setup-notice-spotify-user-not-allowed":
      return notice("spotify_user_not_allowed");
    case "setup-notice-spotify-app-rejected":
      return notice("spotify_app_rejected");
    case "setup-notice-wrong-spotify-account":
      return notice("wrong_spotify_account");
    case "setup-notice-wrong-spotify-account-unnamed":
      return notice("wrong_spotify_account", false);
    case "setup-notice-spotify-account-in-use-elsewhere":
      return notice("spotify_account_in_use_elsewhere");
    case "setup-notice-spotify-error":
      return notice("spotify_error");
    case "setup-notice-authentication-failed":
      return notice("authentication_failed");
  }
}
/** Fixture-only setup sessions and the client-ID save. Other requests are delegated. */
export function createSetupFixtures(scenario: string) {
  const known = (setupScenarios as readonly string[]).includes(scenario);
  const name = scenario as SetupScenario;
  let setup = known ? initial(name) : base;
  return async (
    path: string,
    method: string,
    init?: RequestInit,
  ): Promise<Response | null> => {
    if (!known) return null;
    if (path === "/api/session" && method === "GET")
      return json({
        ...signedIn,
        user: {
          ...signedIn.user,
          display_name: name === "setup-unnamed" ? null : signedIn.user.display_name,
        },
        setup,
      });
    if (path !== "/api/workspace/spotify-app") return null;
    if (method !== "PUT")
      return json(failure("Method not allowed.", "method_not_allowed", false), 405);
    if (new Headers(init?.headers).get("X-CSRFToken") !== signedIn.csrf_token)
      return json(failure("Missing fixture CSRF.", "csrf_failed", false), 400);
    if (name === "setup-save-invalid")
      return json(failure("That isn't a client ID.", "invalid_client_id", false), 400);
    if (name === "setup-save-in-use")
      return json(
        failure("This app belongs to another workspace.", "app_in_use_elsewhere", false),
        409,
      );
    if (name === "setup-save-rate-limit")
      return json(
        { ...failure("Wait before saving again.", "rate_limited", true), retry_after: 60 },
        429,
        { "Retry-After": "60" },
      );
    if (name === "setup-save-unavailable")
      return json(failure("Saving is unavailable.", "lock_timeout", true), 503);
    const body = JSON.parse(String(init?.body)) as { client_id: string };
    setup = {
      ...setup,
      spotify_app: "unchecked",
      spotify_connected: false,
      broken_reason: null,
      connect_notice: null,
    };
    return json({
      success: true,
      client_id: body.client_id.toLowerCase(),
      status: setup.spotify_app,
    });
  };
}
