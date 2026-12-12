import type { Algorithm } from "../../../api/contracts.ts";
import type { ExternalIntent, Snapshot, TrackLock } from "./types.ts";
export function parameterDefaults(
  algorithm: Algorithm,
): Record<string, string> {
  return Object.fromEntries(
    Object.entries(algorithm.parameters).map(([key, p]) => [
      key,
      String(p.default),
    ]),
  );
}
export function parameterErrors(
  algorithm: Algorithm,
  values: Readonly<Record<string, string>>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const [key, p] of Object.entries(algorithm.parameters)) {
    const value = values[key] ?? "";
    if (p.type === "string") {
      if (!p.options.includes(value))
        errors[key] = "Choose one of the listed options.";
      continue;
    }
    const number = Number(value);
    if (!value.trim() || !Number.isFinite(number))
      errors[key] = "Enter a number.";
    else if (p.type === "integer" && !Number.isInteger(number))
      errors[key] = "Enter a whole number.";
    else if (p.min !== undefined && number < p.min)
      errors[key] = `Enter at least ${p.min}.`;
    else if (p.max !== undefined && number > p.max)
      errors[key] = `Enter at most ${p.max}.`;
  }
  return errors;
}
const lockActive = (
  l: Pick<TrackLock, "lock_tier" | "expires_at">,
  now: number,
) =>
  l.lock_tier === "super" ||
  l.expires_at === null ||
  (snapshotDate(l.expires_at)?.getTime() ?? 0) > now;
export interface LockResolution {
  /** Draft rows held, by occurrence key. */
  held: Record<string, boolean>;
  /** The pin holding each held row. */
  byKey: Record<string, TrackLock>;
  /** The rows each pin holds (never more than one). */
  keysByLock: Record<number, string[]>;
  /** Pins whose row cannot be told from another copy; they hold nothing. */
  conflicts: Record<number, string>;
}
const stamp = (value: string | null | undefined) =>
  snapshotDate(value ?? null)?.getTime() ?? null;
type LockRow = { key: string; uri: string; added_at?: string | null };

/** A smaller group of same-date copies cannot prove which pinned row survived. */
export function pinsWithFewerMatchingCopies(
  before: readonly LockRow[],
  after: readonly LockRow[],
  locks: readonly TrackLock[],
): number[] {
  const now = Date.now();
  const legacyPins = locks.filter((lock) => stamp(lock.added_at) === null);
  // Use the saved rows even if the pinned row was removed from the local draft.
  const previous = legacyPins.length
    ? resolveLocks(before, before, legacyPins, undefined, now)
    : undefined;
  return locks.flatMap((lock) => {
    if (!lockActive(lock, now)) return [];
    const previousKey = previous?.keysByLock[lock.id]?.[0];
    const fingerprint = stamp(lock.added_at) ??
      stamp(before.find((row) => row.key === previousKey)?.added_at);
    if (fingerprint === null) return [];
    const matches = (row: LockRow) =>
      row.uri === lock.track_uri && stamp(row.added_at) === fingerprint;
    const previousCount = before.filter(matches).length;
    if (previousCount < 2) return [];
    const remainingCount = after.filter(matches).length;
    return remainingCount > 0 && remainingCount < previousCount ? [lock.id] : [];
  });
}

/**
 * Find each pin's saved row before checking whether it is still in the draft.
 * The URI and added_at identify a dated pin. When dates tie, use the saved
 * slot. A legacy pin can also use that slot for identical predating copies.
 * An ambiguous pin holds nothing and is reported as a conflict.
 */
export function resolveLocks(
  baseline: readonly LockRow[],
  working: readonly { key: string; uri: string }[],
  locks: readonly TrackLock[],
  known: ReadonlyMap<number, string> = new Map(),
  now = Date.now(),
  reloadConflicts?: ReadonlySet<number>,
): LockResolution {
  const out: LockResolution = {
    held: {},
    byKey: {},
    keysByLock: {},
    conflicts: {},
  };
  const saved = new Map(baseline.map((r) => [r.key, r]));
  const inDraft = new Map(working.map((r) => [r.key, r.uri]));
  for (const lock of locks) {
    if (!lockActive(lock, now)) continue;
    const copies = baseline.filter((r) => r.uri === lock.track_uri),
      pinned = saved.get(known.get(lock.id) ?? ""),
      pinnedRow = pinned?.uri === lock.track_uri ? pinned : undefined,
      atSlot = baseline[lock.position],
      slotRow = atSlot?.uri === lock.track_uri ? atSlot : undefined,
      fingerprint = stamp(lock.added_at);
    let keys: string[] | null;
    if (reloadConflicts?.has(lock.id)) {
      keys = null;
    } else if (fingerprint !== null) {
      const match = copies.filter((r) => stamp(r.added_at) === fingerprint);
      if (match.length === 0 && copies.some((r) => stamp(r.added_at) === null)) keys = null;
      else if (match.length <= 1) keys = match.map((r) => r.key);
      else keys = slotRow && match.includes(slotRow) ? [slotRow.key] : null;
    } else if (copies.some((r) => stamp(r.added_at) !== null)) {
      const made = stamp(lock.created_at),
        before = copies.filter((r) => {
          const at = stamp(r.added_at);
          return made !== null && at !== null && at <= made;
        }),
        unknown = copies.some((r) => stamp(r.added_at) === null);
      if (unknown || made === null) keys = null;
      else if (before.length <= 1) keys = before.map((r) => r.key);
      else if (
        slotRow &&
        before.includes(slotRow) &&
        before.every((r) => stamp(r.added_at) === stamp(slotRow.added_at))
      ) keys = [slotRow.key];
      else keys = null;
    } else if (pinnedRow) {
      keys = [pinnedRow.key];
    } else if (slotRow) {
      keys = [slotRow.key];
    } else keys = copies.length <= 1 ? copies.map((r) => r.key) : null;
    if (keys === null) {
      out.keysByLock[lock.id] = [];
      out.conflicts[lock.id] =
        "Shuffify cannot tell which copy was pinned. Use \"Unlock all tracks now\", then pin the copy you want.";
      continue;
    }
    keys = keys.filter((key) => inDraft.get(key) === lock.track_uri);
    out.keysByLock[lock.id] = keys;
    for (const key of keys) {
      out.held[key] = true;
      out.byKey[key] ??= lock;
    }
  }
  return out;
}
export function lockLabel(
  lock: Pick<TrackLock, "lock_tier" | "expires_at">,
): string {
  return lock.lock_tier === "super"
    ? "Super-locked"
    : lock.expires_at && Number.isFinite(Date.parse(lock.expires_at))
      ? `Locked until ${snapshotDate(lock.expires_at)!.toLocaleDateString()}`
      : "Locked";
}
export function lockAction(
  lock: Pick<TrackLock, "lock_tier"> | undefined,
): string {
  return !lock
    ? "Lock for 30 days"
    : lock.lock_tier === "standard"
      ? "Lock permanently"
      : "Unlock";
}
export function externalIntent(value: string): ExternalIntent {
  const input = value.trim();
  if (!input) throw Error("Enter a playlist link or a playlist name.");
  if (input.length > 200) throw Error("Use at most 200 characters.");
  return /^(?:https?:\/\/|spotify:playlist:)/iu.test(input) ||
    /^[A-Za-z0-9]{22}$/u.test(input)
    ? { url: input }
    : { query: input };
}
export function duration(ms: number | null): string {
  if (ms === null || !Number.isFinite(ms)) return "Duration unavailable";
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
export function snapshotType(type: string): string {
  return (
    (
      {
        auto_pre_shuffle: "Pre-shuffle",
        auto_pre_raid: "Pre-Collect",
        auto_pre_commit: "Workshop backup",
        auto_pre_rotate: "Before rotation",
        auto_pre_drip: "Before Drip",
        scheduled_pre_execution: "Auto-backup",
        manual: "Manual",
      } as Record<string, string>
    )[type] ?? "Snapshot"
  );
}
export function snapshotDate(value: string | null): Date | null {
  if (!value) return null;
  const d = new Date(
    /(?:Z|[+-]\d{2}:\d{2})$/iu.test(value) ? value : `${value}Z`,
  );
  return Number.isFinite(d.getTime()) ? d : null;
}
export function groupSnapshots<T extends Pick<Snapshot, "created_at">>(
  snapshots: readonly T[],
  now = Date.now(),
): { label: string; snapshots: T[] }[] {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const yesterday = new Date(today);
  yesterday.setDate(yesterday.getDate() - 1);
  const groups = [
    { label: "Today", snapshots: [] as T[] },
    { label: "Yesterday", snapshots: [] as T[] },
    { label: "Older", snapshots: [] as T[] },
  ];
  for (const snapshot of snapshots) {
    const date = snapshotDate(snapshot.created_at);
    const i = date && date >= today ? 0 : date && date >= yesterday ? 1 : 2;
    groups[i]!.snapshots.push(snapshot);
  }
  return groups.filter((g) => g.snapshots.length > 0);
}
export function trackDifference(count: number, current: number): string {
  const delta = count - current;
  return delta === 0
    ? "Same track count"
    : `${delta > 0 ? "+" : "−"}${Math.abs(delta)} track${Math.abs(delta) === 1 ? "" : "s"}`;
}
export function relativeTime(value: string | null, now = Date.now()): string {
  const date = snapshotDate(value);
  if (!date) return "Date unavailable";
  const age = Math.max(0, now - date.getTime());
  if (age < 60000) return "Just now";
  if (age < 3600000) {
    const n = Math.floor(age / 60000);
    return `${n} minute${n === 1 ? "" : "s"} ago`;
  }
  if (age < 86400000) {
    const n = Math.floor(age / 3600000);
    return `${n} hour${n === 1 ? "" : "s"} ago`;
  }
  return date.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}
