import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { build } from "vite";

import { apiPaths, forwardedPaths } from "../edge/visitor.ts";
import { securityHeaders } from "../security-headers.ts";

const web = dirname(dirname(fileURLToPath(import.meta.url)));

// The Routing Middleware's function, at functions/<name>.func in the output.
const visitorMiddleware = "visitor";

const noStore = {
  "Cache-Control": "no-store",
  "CDN-Cache-Control": "no-store",
  "Vercel-CDN-Cache-Control": "no-store",
};

export function apiOrigin(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
      throw new Error("Invalid origin");
    }
    return url.origin;
  } catch {
    throw new Error("RAILWAY_API_URL must be an HTTPS origin without credentials, path, query or fragment.");
  }
}

async function validateRelease(directory, relative = "") {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const name = relative ? `${relative}/${entry.name}` : entry.name;
    const path = join(directory, entry.name);
    if (entry.isSymbolicLink()) throw Error(`Release output cannot contain a symlink: ${name}`);
    if (entry.isDirectory()) {
      await validateRelease(path, name);
    } else if (/\.html?$/i.test(name)) {
      const html = await readFile(path, "utf8");
      if (/CONTACT_ADDRESS/i.test(html))
        throw Error(`Unresolved public contact placeholder in ${name}.`);
      if (/<script(?![^>]*\bsrc=)[^>]*>|<style\b|\s(?:style|on\w+)\s*=/i.test(html))
        throw Error(`Inline behavior is forbidden in release HTML: ${name}`);
    } else if (/\.m?js$/i.test(name)) {
      const script = await readFile(path, "utf8");
      if (["__foundation", "foundation-fixture-intent", "fixture-csrf", "FixtureApp"].some((marker) => script.includes(marker)))
        throw Error(`Fixture code is forbidden in release assets: ${name}`);
    }
  }
}

// The middleware as one self-contained ES module: an Edge Runtime function
// reads its environment when it runs, so no value is written into the output.
async function buildVisitorMiddleware(output) {
  const directory = join(output, "functions", `${visitorMiddleware}.func`);
  await build({
    configFile: false,
    root: web,
    publicDir: false,
    logLevel: "warn",
    build: {
      outDir: directory,
      emptyOutDir: false,
      lib: { entry: join(web, "edge", "visitor.ts"), formats: ["es"], fileName: () => "index.js" },
      minify: false,
      reportCompressedSize: false,
    },
  });
  const manifest = { runtime: "edge", entrypoint: "index.js", envVarsInUse: ["EDGE_ORIGIN_SECRET"] };
  await writeFile(join(directory, ".vc-config.json"), JSON.stringify(manifest, null, 2) + "\n");
}

export async function buildVercelOutput({ root, apiUrl }) {
  const origin = apiOrigin(apiUrl);
  const source = join(root, "dist");
  await Promise.all(["index.html", "terms.html", "privacy.html", "signin.html"].map((name) => readFile(join(source, name))));
  await validateRelease(source);
  const output = join(root, ".vercel", "output");
  const stripInternal = (type) => ["x-raccoon-", "x-middleware-"].map((prefix) => ({
    type, op: "delete", target: { key: { pre: prefix } },
  }));
  const toApi = { dest: `${origin}/$1`, headers: noStore, transforms: stripInternal("response.headers") };
  const config = {
    version: 3,
    routes: [
      { src: "^/(.*)$", headers: securityHeaders, continue: true },
      // A 10,000-track preview fits Flask's 8 MiB limit but exceeds Vercel's Edge body limit.
      // It requires authentication and has no visitor-address guard.
      {
        src: "^/(api/workshop/[^/]+/preview-shuffle/?)$",
        ...toApi,
        transforms: [...stripInternal("request.headers"), ...toApi.transforms],
      },
      { src: forwardedPaths, middlewarePath: visitorMiddleware, continue: true },
      ...apiPaths.map((path) => ({ src: `^/(${path})$`, ...toApi })),
      { src: "^/signin/?$", dest: "/signin.html" },
      { src: "^/guide/?$", dest: "/guide.html" },
      { src: "^/terms/?$", dest: "/terms.html" },
      { src: "^/privacy/?$", dest: "/privacy.html" },
      { handle: "filesystem" },
      { src: "^/(?:assets|fonts|images)(?:/.*)?$", status: 404 },
      { src: "^/.*\\.[^/]+$", status: 404 },
      { src: "^/.*$", dest: "/index.html" },
    ],
  };
  await rm(output, { recursive: true, force: true });
  await mkdir(output, { recursive: true });
  await cp(source, join(output, "static"), { recursive: true });
  await buildVisitorMiddleware(output);
  await writeFile(join(output, "config.json"), JSON.stringify(config, null, 2) + "\n");
  return config;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  await buildVercelOutput({ root: process.cwd(), apiUrl: process.env.RAILWAY_API_URL });
  console.log("Built static Vercel output, the visitor middleware and same-origin API routes.");
}
