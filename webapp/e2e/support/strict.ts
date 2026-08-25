/**
 * The base test: one that fails when the browser complains, whether or not the
 * assertions looked.
 *
 * This is the check the suite was written for. A missing `mime.types` at the
 * edge once meant the browser refused to execute the bundle, so no screen
 * rendered at all — and every check in CI passed, because every check was a
 * status code and every status code was 200. The browser said what was wrong,
 * out loud, in a console nobody was reading. So the console is an assertion
 * here rather than somewhere to look afterwards, and a Content-Security-Policy
 * violation, an uncaught exception and a failed subresource all end the test.
 *
 * The policy violations are collected from `securitypolicyviolation` rather
 * than by matching the console text. Chromium words its refusals differently
 * per directive and rephrases them between versions, so a guard built on that
 * prose is one that stops working without saying so; the DOM event is the
 * browser's own structured report. The console listener stays as the net for
 * everything else.
 */

import { test as base, expect, type ConsoleMessage } from "@playwright/test";
import { isFaked } from "./routes";

/** What the page reports when a directive refuses something. */
interface PolicyViolation {
  directive: string;
  blocked: string;
}

/**
 * Named on the window because `exposeFunction` is the only channel out of the
 * page that a strict `script-src` cannot interfere with: it is installed
 * through the protocol rather than as a script the policy has to allow.
 */
const REPORTER = "__reportPolicyViolation";

/**
 * Whether a console error is the browser narrating a status a fixture chose.
 *
 * Chromium logs an error for every non-2xx response, and most of the states
 * worth testing here are non-2xx: 401 is the ordinary signed-out answer that
 * three login tests begin from, 409 is how the routing policy refuses, 403 is
 * how an admin route turns a regular user away. Without this the guard would
 * fail every test that arranged one — which is to say it would be unusable
 * exactly where the screens are most worth driving.
 *
 * Judged by the address the message points at rather than by its wording. The
 * failure this whole suite exists for reports against the *page's* URL, not an
 * API path — "Refused to execute script from … because its MIME type … is not
 * executable" is logged against the document that tried to load it — so it is
 * still a complaint, and `harness.spec.ts` proves that rather than asserting it
 * here in a comment.
 */
function isArrangedStatus(message: ConsoleMessage): boolean {
  const { url } = message.location();
  if (url === "") return false;
  try {
    return isFaked(new URL(url).pathname);
  } catch {
    // A location that is not a URL is not one of ours, so it stays a complaint.
    return false;
  }
}

export const test = base.extend<{ quietBrowser: void }>({
  quietBrowser: [
    async ({ page }, use) => {
      const complaints: string[] = [];

      await page.exposeFunction(REPORTER, (violation: PolicyViolation) => {
        complaints.push(
          `Content-Security-Policy refused ${violation.blocked || "something"} ` +
            `under ${violation.directive}`,
        );
      });

      // An init script rather than a listener added after navigation: a policy
      // that blocks the very first script blocks it before any test code could
      // have subscribed, which is precisely the failure worth catching.
      await page.addInitScript((reporter: string) => {
        document.addEventListener("securitypolicyviolation", (event) => {
          const report = (window as unknown as Record<string, unknown>)[reporter];
          if (typeof report === "function") {
            (report as (violation: PolicyViolation) => void)({
              directive: event.effectiveDirective,
              blocked: event.blockedURI,
            });
          }
        });
      }, REPORTER);

      page.on("console", (message) => {
        if (message.type() !== "error") return;
        if (isArrangedStatus(message)) return;
        complaints.push(`console error: ${message.text()}`);
      });
      page.on("pageerror", (error) => {
        complaints.push(`uncaught: ${error.message}`);
      });

      await use();

      // Reported as a list rather than one at a time: a broken policy produces
      // a dozen of these and the first one alone rarely names the cause.
      expect(complaints, "the browser complained while this test ran").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
