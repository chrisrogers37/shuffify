export async function submitWaitlistRequest(
  kind: "signup" | "claim",
  payload: { email: string } | { token: string },
): Promise<boolean> {
  const response = await fetch(kind === "signup" ? "/api/waitlist" : "/api/waitlist/claim", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(payload),
  });
  if (response.status !== (kind === "signup" ? 202 : 200)) return false;
  const result: unknown = await response.json();
  return !!result && typeof result === "object" &&
    "accepted" in result && result.accepted === true;
}
