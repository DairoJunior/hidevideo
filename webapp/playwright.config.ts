import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests for the static export.
 *
 * The suite exists because everything else that verified this app was a status
 * code. A missing `mime.types` at the edge once meant the bundle was served as
 * `application/octet-stream`, the browser refused to execute it, and not one
 * screen rendered — while every check in CI passed, because every check was a
 * 200. Nothing that reads a status code can see that. So these tests open the
 * export in a real browser and ask the dumbest question there is: does the
 * screen appear, and can it be used.
 *
 * It runs against `out/`, served by `e2e/serve.mjs` with the headers from
 * `out/_headers` — the deployed Content-Security-Policy included, which is the
 * point of serving it that way. There is no database, no bucket and no worker
 * platform: `e2e/support/api.ts` answers every request instead.
 */

/**
 * A port rather than a socket, and a fixed one, so the CSP the server replays
 * describes the origin the browser is actually on.
 */
const PORT = Number(process.env["E2E_PORT"] ?? 4319);

// 127.0.0.1 rather than a hostname: it is a secure context, which
// `crypto.randomUUID` in the upload path requires, and it is exempt from the
// policy's `upgrade-insecure-requests` — the two things that would otherwise
// make the deployed headers unusable over plain HTTP.
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: "./e2e",

  fullyParallel: true,
  forbidOnly: process.env["CI"] !== undefined,

  /*
   * No retries, on purpose. Every answer these tests get comes from a fixture
   * in the same process, so a test that passes on the second attempt is hiding
   * a race in the app or in the suite — and retrying is how that becomes
   * permanent.
   */
  retries: 0,
  // Spread rather than assigned undefined: `exactOptionalPropertyTypes` draws a
  // distinction between "absent" and "present but undefined", and the whole
  // point of leaving it absent locally is to get Playwright's own default
  // instead of a number chosen here. Two in CI, because a shared runner has
  // fewer cores than the machine this was written on and a browser per worker
  // is the expensive part.
  ...(process.env["CI"] !== undefined ? { workers: 2 } : {}),

  reporter: process.env["CI"] !== undefined ? [["github"], ["list"]] : [["list"]],

  use: {
    baseURL: BASE_URL,
    // Kept for a failure and thrown away otherwise: a trace is worth tens of
    // megabytes and is only ever read after something went wrong.
    trace: "retain-on-failure",
  },

  /*
   * One engine. The failures this suite is for — a bundle that will not
   * execute, a policy that blocks it, a screen that renders nothing — are not
   * engine-specific, and paying for three browser downloads on every CI run to
   * learn the same thing three times is not worth it. Firefox and WebKit are a
   * `projects` entry away if a rendering difference ever costs anybody an hour.
   */
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],

  webServer: {
    command: "node e2e/serve.mjs",
    url: BASE_URL,
    // Locally the export is usually already being served; in CI it never is,
    // and reusing something unknown there would test whatever happened to be
    // listening.
    reuseExistingServer: process.env["CI"] === undefined,
    stdout: "pipe",
    stderr: "pipe",
  },
});
