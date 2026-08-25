/**
 * A tombstone, not a feature. This file used to be the caching worker.
 *
 * It precached the shell under `hidevideo-shell-v6` (later `-v9`), and a
 * browser that ever loaded the old UI still holds that registration: a worker
 * outlives the page that installed it, so after the cutover it keeps answering
 * from its own cache and no deploy changes anything the person can see. The
 * only thing that reaches them is a newer worker at this same URL, which the
 * browser re-fetches on its own whenever a page in scope is opened. So the
 * demolition ships as the file it replaces.
 *
 * There are two copies of it, and both are load-bearing. This one is what
 * FastAPI serves from `frontend/`; `webapp/public/service-worker.js` is what
 * Cloudflare Pages serves with the SPA. During the strangler cutover the edge
 * decides which origin answers `/service-worker.js` for a given browser, and a
 * copy that was left as a cache would re-arm the worker the other copy had
 * just buried — the outcome would depend on routing rather than on code.
 * `tests/test_service_worker_tombstone.js` runs the same suite against both so
 * they cannot drift apart quietly.
 *
 * Nothing registers this any more: `frontend/index.html` unregisters instead,
 * and the SPA never had a worker. That is what makes deleting every cache here
 * safe — see the note in the SPA's copy — and it is why this file can only be
 * reached by a registration that already exists.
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
 *    served from them again in the window before the reload. Every cache on
 *    the origin, not the two names we happen to know: a name we forgot is
 *    exactly the stale shell this exists to remove.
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
