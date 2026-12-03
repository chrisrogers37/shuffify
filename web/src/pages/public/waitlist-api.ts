export async function readWaitlistEnabled(signal: AbortSignal): Promise<boolean> {
  const response = await fetch("/api/waitlist", {
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) return false;
  const result: unknown = await response.json();
  return !!result && typeof result === "object" &&
    "open" in result && result.open === true;
}

export async function submitWaitlistRequest(
  kind: "signup" | "claim",
  payload: { email: string } | { token: string },
): Promise<"accepted" | "unavailable" | "refused"> {
  const response = await fetch(kind === "signup" ? "/api/waitlist" : "/api/waitlist/claim", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  if (response.status === 404) return "unavailable";
  if (response.status !== (kind === "signup" ? 202 : 200)) return "refused";
  const result: unknown = await response.json();
  return !!result && typeof result === "object" &&
    "accepted" in result && result.accepted === true ? "accepted" : "refused";
}
