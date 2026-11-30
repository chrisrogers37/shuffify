import { test } from "node:test";
import assert from "node:assert/strict";
const { resolveSetupRoute, setupState, setupStepPaths } = await import(
  "../src/app/setup-routing.ts"
);

const appRoutes = [
  "/library",
  "/activity",
  "/routines",
  "/settings",
  "/workshop/7",
  "/playlist/7/setup",
];
const setupIndex = ["/setup", "/setup/"];
const unknownSteps = ["/setup/5", "/setup/0", "/setup/problem/extra", "/setup/1/2"];
const render = null;

// Each row is the routing table: app routes, /setup, the steps, /setup/problem and /.
const table = {
  none: ["/setup/1", "/setup/1", render, "/setup/1", "/setup/1"],
  unchecked: ["/setup/4", "/setup/4", render, "/setup/4", "/setup/4"],
  broken: ["/setup/problem", "/setup/problem", render, render, "/setup/problem"],
  ok: [render, "/library", "/library", "/library", "/library"],
};

for (const [state, [app, index, step, problem, landing]] of Object.entries(table)) {
  test(`a ${state} workspace lands where the routing table says`, () => {
    for (const path of appRoutes) assert.equal(resolveSetupRoute(state, path), app, path);
    for (const path of setupIndex) assert.equal(resolveSetupRoute(state, path), index, path);
    for (const path of setupStepPaths) {
      assert.equal(resolveSetupRoute(state, path), step, path);
      assert.equal(resolveSetupRoute(state, `${path}/`), step, `${path}/`);
      assert.equal(resolveSetupRoute(state, path.toUpperCase()), step, path.toUpperCase());
    }
    assert.equal(resolveSetupRoute(state, "/setup/problem"), problem);
    assert.equal(resolveSetupRoute(state, "/Setup/Problem"), problem, "/Setup/Problem");
    assert.equal(resolveSetupRoute(state, "/SETUP"), index, "/SETUP");
    assert.equal(resolveSetupRoute(state, "/"), landing);
  });

  test(`an unknown setup step sends a ${state} workspace where /setup resumes`, () => {
    for (const path of unknownSteps) assert.equal(resolveSetupRoute(state, path), index, path);
  });
}

test("a signed-out person stays on the page they asked for", () => {
  for (const path of [...appRoutes, ...setupIndex, ...setupStepPaths, "/setup/problem", "/setup/9", "/"])
    assert.equal(resolveSetupRoute("signed_out", path), null, path);
});

test("no state redirects a page to itself", () => {
  const paths = [...appRoutes, ...setupIndex, ...setupStepPaths, "/setup/problem", ...unknownSteps, "/"];
  for (const state of [...Object.keys(table), "signed_out"])
    for (const path of paths) assert.notEqual(resolveSetupRoute(state, path), path, `${state} ${path}`);
});

test("a redirect lands on a page that renders, in one hop", () => {
  const paths = [...appRoutes, ...setupIndex, ...setupStepPaths, "/setup/problem", ...unknownSteps, "/"];
  for (const state of Object.keys(table))
    for (const path of paths) {
      const target = resolveSetupRoute(state, path);
      if (target !== null) assert.equal(resolveSetupRoute(state, target), null, `${state} ${path} -> ${target}`);
    }
});

test("the state comes from the session's Spotify app status, never from spotify_connected", () => {
  const session = (setup) => ({
    success: true,
    signed_in: true,
    user: { id: "person-1", display_name: "Alice", image_url: null },
    csrf_token: "token",
    notice: null,
    ...(setup ? { setup } : {}),
  });
  const setup = (spotify_app, spotify_connected) => ({
    spotify_app,
    spotify_connected,
    redirect_url: "https://example.invalid/spotify/callback",
    connect_notice: null,
    broken_reason: spotify_app === "broken" ? "app_rejected" : null,
    paused_schedules: 0,
    spotify_display_name: null,
  });
  assert.equal(setupState({ success: true, signed_in: false, user: null, notice: null }), "signed_out");
  for (const status of ["none", "unchecked", "broken", "ok"])
    for (const connected of [true, false])
      assert.equal(setupState(session(setup(status, connected))), status);
  assert.equal(setupState(session(null)), "ok");
});
