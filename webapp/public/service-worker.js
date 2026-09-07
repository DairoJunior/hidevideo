/**
 * A tombstone, not a feature. Nothing in this app wants a service worker.
 *
 * The old UI registered a caching worker at this exact URL and it precached
 * the application shell under `hidevideo-shell-v6` (later `-v9`). A browser
 * that ran that page still holds that registration, and the worker outlives
 * the page that installed it: after the cutover it keeps answering from its
 * cache, so the person sees the old app and every deploy after that changes
 * nothing they can see. There is no server-side remedy — the stale bytes are
 * on their disk, and they never ask us for them.
 *
 * The one thing the browser does still do is check *this* URL for a newer
 * worker when a page in scope is opened. So this file replaces the caching
 * worker at the same address, and its whole job is to take itself apart:
 * claim the open pages, delete the caches, unregister, reload once. After that
 * the origin has no worker and no cache, and the SPA is served the way any
 * other static site is.
 *
 * The delete is unconditional — every cache on the origin, not the two names
 * we happen to know. A name we forgot is exactly the stale shell this exists
 * to remove, and nothing else on this origin keeps a cache. That is only safe
 * while it stays true: if the SPA ever ships a worker of its own, this file
 * has to be deleted in the same commit, or it will eat that worker's cache.
 *
 * When it can be deleted: when no browser in the field still holds the old
 * registration. That is not observable from here, and a tombstone that is
 * fetched by nobody costs nothing, so the honest answer is to leave it until
 * the legacy UI itself is deleted.
 *
 * Deliberately absent: a `fetch` handler. Without one the browser is allowed
 * to skip this worker entirely for navigations and subresources, so between
 * activation and the reload there is no code here that could serve a cached
 * byte. A pass-through handler would only add a hop and keep the worker alive.
 * Also absent: the old worker's `CLEAR_PRESENTATION_CACHE` handler. Nothing in
 * either UI ever posted that message — it was a hook waiting for a caller that
 * never arrived — and a `postMessage` no one listens for is a no-op anyway,
 * not an error.
 */

self.addEventListener("install", (event) => {
  // Do not wait for the old worker's clients to close. The old worker IS the
  // problem, and "activates on the next visit" means one more visit served
  // from the stale cache — which is the visit where the user gives up.
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(demolish());
});

/**
 * Remove every trace of the old worker, then reload the pages it was serving.
 *
 * The order matters and each step depends on the one before it:
 *
 * 1. Delete the caches while we are still the active worker, so nothing can be
 *    served from them again in the window before the reload.
 * 2. Claim the open pages. `navigate()` below is only allowed on a client this
 *    worker controls, and a page loaded under the old worker is not ours until
 *    we claim it — without this the reload silently does nothing.
 * 3. Unregister. Done *before* the reload on purpose: the reloaded page then
 *    starts with no registration at all, which is what makes the reload happen
 *    once. A reload loop is worse than a stale shell — the stale shell is at
 *    least usable — and this is where one would come from, so it is worth
 *    saying why there cannot be one. `activate` fires once per worker, this
 *    file's bytes do not change between deploys so no later update installs a
 *    second copy, and the page that comes back is uncontrolled. There is no
 *    second pass, and no flag to persist to prove it.
 */
async function demolish() {
  const names = await caches.keys();
  await Promise.all(names.map((name) => caches.delete(name)));

  await self.clients.claim();
  await self.registration.unregister();

  const pages = await self.clients.matchAll({ type: "window" });
  await Promise.all(
    pages.map(async (page) => {
      try {
        // Same URL: this is a reload, not a redirect. Whatever the person was
        // looking at is what the new stack should render for them.
        await page.navigate(page.url);
      } catch {
        // A client can refuse to be navigated — it is not a top-level window,
        // or its URL is no longer ours to load. Leaving it alone costs that
        // one tab a manual refresh; the caches and the registration are
        // already gone either way, so there is nothing left to retry against.
      }
    }),
  );
}
