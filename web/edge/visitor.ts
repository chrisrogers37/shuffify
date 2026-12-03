import { ipAddress } from "@vercel/functions/headers";
import { next } from "@vercel/functions/middleware";

/**
 * The paths the site forwards to the api, as route patterns without their
 * leading "^/" and trailing "$". The build output runs this middleware on
 * them, ahead of the rewrites.
 */
export const apiPaths = [
  "api(?:/.*)?",
  "(?:login|logout|health|auth/google/callback|spotify/connect|spotify/callback)/?",
];

/** Every forwarded path, as one route pattern. */
export const forwardedPaths = `^/(?:${apiPaths.join("|")})$`;

const forwarded = new RegExp(forwardedPaths);

/**
 * Routing Middleware for the forwarded paths. It sends the api the visitor's
 * address in X-Raccoon-Visitor, with X-Raccoon-Origin set to the value the api
 * shares with this function, after dropping any value the request carried in
 * either header. A deployment without the value, such as a preview, sends
 * neither header.
 */
export default function visitor(request: Request): Response {
  if (!forwarded.test(new URL(request.url).pathname)) return next();
  const headers = new Headers(request.headers);
  headers.delete("x-raccoon-visitor");
  headers.delete("x-raccoon-origin");
  const address = ipAddress(request);
  const value = process.env.EDGE_ORIGIN_SECRET;
  if (address && value) {
    headers.set("x-raccoon-visitor", address);
    headers.set("x-raccoon-origin", value);
  }
  return next({ request: { headers } });
}
