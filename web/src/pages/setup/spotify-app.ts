import type { ApiClient } from "../../api/client.ts";
import type { SpotifyAppContext, SpotifyAppStatus } from "../../api/contracts.ts";
import { ApiRequestError, UnauthorizedError } from "../../api/errors.ts";

/** A Spotify client ID is 32 hexadecimal characters, nothing around them. */
export const isClientId = (value: string) => /^[0-9a-f]{32}$/iu.test(value);

export type SaveOutcome =
  | { kind: "saved"; status: SpotifyAppStatus }
  | { kind: "invalid" }
  | { kind: "in_use" }
  | { kind: "rate_limited" }
  | { kind: "unavailable" }
  | { kind: "signed_out" }
  | { kind: "failed" };

/** Saves the workspace's client ID; each refusal becomes an outcome the page words itself. */
export async function saveClientId(
  api: ApiClient,
  clientId: string,
): Promise<SaveOutcome> {
  try {
    const result = await api.request<SpotifyAppContext>(
      "/api/workspace/spotify-app",
      { method: "PUT", json: { client_id: clientId } },
    );
    return result.status === "completed"
      ? { kind: "saved", status: result.data.status }
      : { kind: "failed" };
  } catch (error) {
    if (error instanceof UnauthorizedError) return { kind: "signed_out" };
    if (!(error instanceof ApiRequestError)) return { kind: "failed" };
    const code = error.error.error_code;
    if (error.status === 400 && code === "invalid_client_id")
      return { kind: "invalid" };
    if (error.status === 409 && code === "app_in_use_elsewhere")
      return { kind: "in_use" };
    if (error.status === 429) return { kind: "rate_limited" };
    if (error.status === 503) return { kind: "unavailable" };
    return { kind: "failed" };
  }
}
