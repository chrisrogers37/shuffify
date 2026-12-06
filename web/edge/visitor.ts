import { ipAddress } from "@vercel/functions/headers";
import { next } from "@vercel/functions/middleware";

/**
 * The paths the site forwards to the api, as route patterns without their
 * leading "^/" and trailing "$". The build bypasses this middleware for
 * large Workshop previews with an earlier external rewrite.
 */
export const apiPaths = [
  "api(?:/.*)?",
  "(?:login|logout|health|auth/google/callback|spotify/connect|spotify/callback)/?",
];

/** Every forwarded path, as one route pattern. */
export const forwardedPaths = `^/(?:${apiPaths.join("|")})$`;

// Vercel matches a route's pattern without regard to case, so this check does
// too: every request the route sends here is one it forwards.
const forwarded = new RegExp(forwardedPaths, "i");

/**
 * Routing Middleware for the forwarded paths. It sends the api the visitor's
 * address in X-Raccoon-Visitor-Authorization, with X-Raccoon-Origin-Authorization set to the value the api
 * shares with this function, after dropping any value the request carried in
 * either header. A deployment without the value, such as a preview, sends
 * neither header.
 */
export default function visitor(request: Request): Response {
  if (!forwarded.test(new URL(request.url).pathname)) return next();
  // Older API releases also redact header names containing "authorization".
  const headers = new Headers(request.headers);
  request.headers.forEach((_value, name) => {
    if (name.startsWith("x-raccoon-") || name.startsWith("x-middleware-")) headers.delete(name);
  });
  const address = ipAddress(request);
  const value = process.env.EDGE_ORIGIN_SECRET;
  if (address && value) {
    // The origin's proxy supplies its own hop. Only send the visitor's IP in
    // the protected header, including while the previous API release serves.
    for (const name of ["forwarded", "x-forwarded-for", "x-real-ip", "x-vercel-forwarded-for"]) headers.delete(name);
    headers.set("x-raccoon-visitor-authorization", address);
    headers.set("x-raccoon-origin-authorization", value);
  }
  return next({ request: { headers } });
}
