import { spotifyGrantHeaders, type ApiClient } from "../../api/client.ts";
import { ProtocolError } from "../../api/errors.ts";
import { id, record } from "../../api/guards.ts";

export interface InboxTrack {
  id: number;
  track_name: string;
  track_artists: string | null;
  source_name: string | null;
  source_playlist_id: string | null;
  created_at: string;
}

export interface InboxDestination {
  target_playlist_id: string;
  target_playlist_name: string;
  pending_count: number;
  tracks: InboxTrack[];
}

export interface InboxSummary {
  success: true;
  workspace_id: number;
  destinations: InboxDestination[];
  next_cursor: string | null;
}

const nullableText = (value: unknown) =>
  value === null || typeof value === "string";
const nonblank = (value: unknown): value is string =>
  typeof value === "string" && !!value.trim();

function isTrack(value: unknown): value is InboxTrack {
  return (
    record(value) &&
    id(value.id) &&
    typeof value.track_name === "string" &&
    nullableText(value.track_artists) &&
    nullableText(value.source_name) &&
    nullableText(value.source_playlist_id) &&
    typeof value.created_at === "string" &&
    Number.isFinite(Date.parse(value.created_at))
  );
}

function isDestination(value: unknown): value is InboxDestination {
  return (
    record(value) &&
    nonblank(value.target_playlist_id) &&
    nonblank(value.target_playlist_name) &&
    id(value.pending_count) &&
    Array.isArray(value.tracks) &&
    value.tracks.length === Math.min(value.pending_count, 3) &&
    value.tracks.every(isTrack) &&
    new Set(value.tracks.map((track) => track.id)).size === value.tracks.length
  );
}

export async function loadInbox(
  api: ApiClient,
  after: string | null,
  signal: AbortSignal,
  onUnauthorized: () => void,
  grant?: string,
): Promise<InboxSummary> {
  const query = after === null ? "" : "?" + new URLSearchParams({ after });
  const response = await api.request<unknown>("/api/inbox" + query, {
    signal,
    cache: "no-store",
    onUnauthorized,
    headers: spotifyGrantHeaders(grant),
  });
  const value = response.status === "completed" && response.data;
  if (
    !record(value) ||
    value.success !== true ||
    !id(value.workspace_id) ||
    !Array.isArray(value.destinations) ||
    value.destinations.length > 20 ||
    !value.destinations.every(isDestination)
  ) {
    throw new ProtocolError("The inbox response is incomplete.");
  }
  const targets = value.destinations.map(
    (destination) => destination.target_playlist_id,
  );
  if (
    new Set(targets).size !== targets.length ||
    (after !== null && targets.includes(after)) ||
    !(
      value.next_cursor === null ||
      (nonblank(value.next_cursor) && value.next_cursor === targets.at(-1))
    )
  ) {
    throw new ProtocolError("The inbox page could not be verified.");
  }
  return {
    success: true,
    workspace_id: value.workspace_id,
    destinations: value.destinations,
    next_cursor: value.next_cursor,
  };
}
