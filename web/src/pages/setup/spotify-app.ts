import type { ApiClient } from "../../api/client.ts";
import type {
  SpotifyAppContext,
  SpotifyAppStatus,
  SpotifyAppUpdateRequest,
} from "../../api/contracts.ts";
import { ApiRequestError, UnauthorizedError } from "../../api/errors.ts";

/**
 * An app's page on Spotify's Developer Dashboard, or its settings page, with
 * nothing around it: the address the save takes, which names only the app's
 * public ID. A bare ID or a secret is neither.
 */
export const isDashboardUrl = (value: string) =>
  /^https:\/\/developer\.spotify\.com\/dashboard\/[0-9a-fA-F]{32}(?:\/settings)?\/?$/u.test(value);

export type SaveOutcome =
  | { kind: "saved"; status: SpotifyAppStatus }
  | { kind: "invalid" }
  | { kind: "rate_limited" }
  | { kind: "unavailable" }
  | { kind: "signed_out" }
  | { kind: "failed" };

/** Saves the app the workspace connects through; each refusal becomes an outcome the page words itself. */
export async function saveDashboardUrl(
  api: ApiClient,
  dashboardUrl: string,
): Promise<SaveOutcome> {
  const body: SpotifyAppUpdateRequest = { dashboard_url: dashboardUrl };
  try {
    const result = await api.request<SpotifyAppContext>(
      "/api/workspace/spotify-app",
      { method: "PUT", json: body },
    );
    return result.status === "completed"
      ? { kind: "saved", status: result.data.status }
      : { kind: "failed" };
  } catch (error) {
    if (error instanceof UnauthorizedError) return { kind: "signed_out" };
    if (!(error instanceof ApiRequestError)) return { kind: "failed" };
    if (error.status === 400 && error.error.error_code === "invalid_dashboard_url")
      return { kind: "invalid" };
    if (error.status === 429) return { kind: "rate_limited" };
    if (error.status === 503) return { kind: "unavailable" };
    return { kind: "failed" };
  }
}
