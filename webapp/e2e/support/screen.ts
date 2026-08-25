/**
 * Reading the screen without tripping over the router.
 *
 * Every message this app raises is announced — `role="alert"` on the errors and
 * refusals, `role="status"` on the waits — which is what makes them findable by
 * the same name a screen reader uses, and worth asserting on by that name
 * rather than by a class. The complication is that Next's client router keeps a
 * live region of its own in every page: an empty `role="alert"` div it writes
 * the new route's title into after a navigation. `getByRole("alert")` therefore
 * always matches at least two elements, and every assertion about a message
 * fails as a strict-mode violation naming an element that never has any text.
 *
 * So the announcer is excluded by its id — the router's own, stable, and the
 * only thing that distinguishes it from a message the app meant to make. A
 * `.error` selector would have been shorter and wrong twice over: it would miss
 * the refusals that are styled as notices, and it would stop testing the thing
 * that matters, which is that the message is announced at all.
 */

import type { Locator, Page } from "@playwright/test";

/** Next's route announcer, which is not a message this app raised. */
const ANNOUNCER = "#__next-route-announcer__";

/** Everything the app is announcing as an error or a refusal, right now. */
export function alerts(page: Page): Locator {
  return page.locator(`[role="alert"]:not(${ANNOUNCER})`);
}

/** Everything it is announcing as progress or an outcome that is not one. */
export function statuses(page: Page): Locator {
  return page.locator(`[role="status"]:not(${ANNOUNCER})`);
}
