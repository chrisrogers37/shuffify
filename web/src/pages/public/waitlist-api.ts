import { record } from "../../api/guards";

export async function readWaitlistEnabled(signal: AbortSignal): Promise<boolean> {
  const response = await fetch("/api/waitlist", {
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) throw new Error("Could not check waitlist availability");
  const result: unknown = await response.json();
  return record(result) && result.open === true;
}

export async function submitWaitlistRequest(
  payload: { email: string } | { token: string },
): Promise<"accepted" | "unavailable" | "refused" | "busy"> {
  const claim = "token" in payload;
  const response = await fetch(claim ? "/api/waitlist/claim" : "/api/waitlist", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  if (!claim && response.status === 429) return "busy";
  if (response.status === 404) return "unavailable";
  if (response.status !== (claim ? 200 : 202)) return "refused";
  const result: unknown = await response.json();
  return record(result) && result.accepted === true ? "accepted" : "refused";
}
