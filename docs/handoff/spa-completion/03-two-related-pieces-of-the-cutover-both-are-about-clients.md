# two related pieces of the cutover. Both are about clients that do not know the SPA exists

- **Group:** `spa-completion` (workflow run `wf_92ec4104-dfc`)
- **Agent id:** `a384f9f5e8a6abac6`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 58
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_92ec4104-dfc/agent-a384f9f5e8a6abac6.jsonl`
- **Superseded attempts** (same task, retried): `a5e02893d191120dd`, `a080b4d455006333b`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `frontend/service-worker.js`
- `tests/test_service_worker_tombstone.js`

## Verification it actually ran

```
cd /Users/user/hidevideo/webapp && cp ../deploy/local-edge/spa-headers.inc /private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/spa-headers.before.inc && npm run verify 2>&1 | tai
```

## What it returned

```json
{
  "summary": "Two clients that do not know the SPA exists: the stale-shell service worker, and the legacy UI's door.\n\nPIECE ONE \u2014 the kill-switch. It now exists twice, and both copies matter. `webapp/public/service-worker.js` (already in the tree from the earlier pass of this task; I read it line by line, kept it) is the tombstone Cloudflare Pages serves with the export: install does `skipWaiting()`, activate deletes *every* cache on the origin (not the two names we know \u2014 a name we forgot is exactly the stale shell), then claims the open pages, unregisters, and navigates each window client to its own URL once. It deliberately has no `fetch` handler, so between activation and the reload there is no code in it that could serve a cached byte. What I added this pass: `frontend/service-worker.js` was still the caching worker (`hidevideo-shell-v9` \u2014 the plan says v6, the code had moved on twice), and FastAPI serves that file's bytes at the same `/service-worker.js` URL. During the strangler cutover the edge decides which origin answers that URL for a given browser, so leaving the legacy copy as a cache meant one copy re-arming the worker the other had just buried \u2014 the outcome would depend on routing rather than on code. It is now the same demolition, which also means backend/main.py needs no code change for the kill-switch: the route already serves whatever is in that file. `tests/test_service_worker_tombstone.js` now runs the whole suite against both copies so they cannot drift apart quietly, and asserts the legacy page no longer calls `serviceWorker.register` (a `register()` left in there would reinstall the tombstone on every visit \u2014 a reload loop where a cache used to be).\n\nThe one-reload guarantee rests on ordering, which is what the suite actually tests: caches gone before anything reloads; claim before navigate (an unclaimed client cannot be navigated); unregister before navigate, so the page that comes back is uncontrolled and finds an uninstalling registration that the spec does not match for a new navigation. There is no persisted flag and nothing to reset.\n\nNothing in `webapp/` registers a service worker of its own \u2014 no `navigator.*` reference anywhere in `webapp/src`, no `next-pwa`/`workbox` dependency, no registration in `layout.tsx`. That absence is what makes \"delete every cache on the origin\" safe rather than reckless, and it is stated in the file: if the SPA ever ships a worker, the tombstone has to be deleted in the same commit.\n\nPIECE TWO \u2014 the flag is not the SPA's, and cannot be. The legacy pages are HTML that FastAPI serves; the check has to happen where they are served or the pages are readable by anyone who types the path, whatever this bundle renders. There is also nothing for the client to read it from: `/health/ready` reports `direct_r2_upload` and `desktop_pairing` but has no `legacy_ui`, and I did not invent a client for a field the API does not return. So the genuinely-mine half is the door: an admin-only `LegacySection` in the SPA's operator panel (in the tree from the earlier pass; I verified its markup, CSS and copy) \u2014 a plain `<a href=\"/legacy/\" target=\"_blank\" rel=\"noopener\">`, not `router.push`, because /legacy/ is another application and the client router would resolve it inside the export and land on the 404 page instead of leaving; `noopener` because the old app shares this origin and could otherwise drive this window through `window.opener`. The copy says in Portuguese that whoever serves those pages decides whether they exist and that the address answers 404 when the flag is off, including for an admin. The FastAPI and edge halves are described below, not written.",
  "files": [
    "/Users/user/hidevideo/frontend/service-worker.js \u2014 written this pass: the caching worker replaced by the tombstone, so the legacy origin cannot re-arm what the SPA origin buries",
    "/Users/user/hidevideo/tests/test_service_worker_tombstone.js \u2014 written this pass: the ordering suite parameterized over both tombstone copies, plus an assertion that the legacy page registers nothing",
    "/Users/user/hidevideo/webapp/public/service-worker.js \u2014 already present from the earlier pass of this task; read and kept unchanged (it is the canonical tombstone, served by Pages)",
    "/Users/user/hidevideo/frontend/index.html \u2014 already present from the earlier pass: registration replaced by an unregister-then-purge (unregister first, because the old worker keeps controlling the document until it unloads and a fetch it intercepts would write the cache straight back)",
    "/Users/user/hidevideo/webapp/scripts/emit-headers.mjs \u2014 already present from the earlier pass: `Cache-Control: no-cache` for /service-worker.js in out/_headers",
    "/Users/user/hidevideo/webapp/src/app/admin/page.tsx \u2014 already present from the earlier pass: the admin-only LegacySection",
    "/Users/user/hidevideo/webapp/src/app/globals.css \u2014 already present from the earlier pass: `.button-link.secondary` so an anchor can take the second-rank button shape"
  ],
  "verification": "`node --test tests/test_service_worker_tombstone.js` from /Users/user/hidevideo: 11 tests, 11 pass, 0 fail \u2014 five behavioural/ordering tests against each of the two tombstone copies plus the legacy-page registration check. I also ran the pre-existing single-copy version before editing it: 5/5 pass, so the SPA copy was already green and my change did not paper over a failure.\n\n`npm run verify` from /Users/user/hidevideo/webapp: PASSED end to end. `tsc --noEmit` clean; `next build` compiled and generated 9 static routes; `emit-headers: 10 pages, 9 inline script hashes, bucket same-origin only`; `check-bundle: 61 files scanned, 42 names, none present`. Confirmed the export actually carries the worker: `webapp/out/service-worker.js` is present at 4644 bytes (identical size to `webapp/public/service-worker.js`) and `out/_headers` contains the `/service-worker.js` \u2192 `Cache-Control: no-cache` rule.\n\nOne thing worth flagging honestly about that command: `npm run build` regenerates `deploy/local-edge/spa-headers.inc`, which is inside the directory I was told not to touch. Its CSP script-src hashes did change \u2014 not from my work, but because another agent's edits to the upload/process pages shifted Next's inline bootstraps. Both that file and `webapp/out/` are gitignored (`.gitignore:67` and `.gitignore:71`), so nothing tracked under deploy/ was modified: `git status --short deploy/` is empty. `git diff --stat` shows my tracked changes only in frontend/service-worker.js (plus the earlier pass's files), and tests/test_service_worker_tombstone.js is untracked.\n\nNot verified: nothing ran in a real browser. Docker was not up in this session, so the demolition sequence (update check \u2192 skipWaiting \u2192 purge \u2192 unregister \u2192 exactly one reload) is verified only by the ordering suite against a stubbed worker global. Nothing committed, nothing staged, nothing stashed.",
  "edge_changes_needed": [
    "deploy/local-edge/nginx.conf, port 8081 (and the equivalent Cloudflare route): send `/legacy/` and `/legacy` to `python_monolith`, so the SPA origin stops answering the legacy path with its own shell.",
    "deploy/local-edge/nginx.conf, port 8081 (and Cloudflare): ALSO send `/css/` and `/js/` to `python_monolith`. This is the part that will look like a mystery if it is missed. The legacy HTML references its assets root-absolutely (`/css/styles.css?v=\u2026`, `/js/app.js?v=\u2026`), so from a page at /legacy/ those requests go to the SPA origin, where `try_files $uri $uri/index.html /index.html` answers 200 with the SPA's HTML shell \u2014 and because the SPA is served with `X-Content-Type-Options: nosniff`, the browser refuses to execute `text/html` as JavaScript. The legacy page then loads blank with no 404 anywhere to explain it, which is exactly the mime.types failure this file's own header comment already warns about. Neither path collides with the export (Next serves its own assets from /_next/static). The alternative is to rewrite the asset URLs in frontend/*.html to /legacy/css/\u2026 \u2014 cheaper at the edge, but it edits four HTML files whose prefix depends on a decision the backend half has not made yet.",
    "Both origins: keep `/service-worker.js` at the ROOT and never move it under `/legacy/`. A worker's scope is capped by the path its script is served from, so a tombstone at `/legacy/service-worker.js` could not claim, purge or unregister the registration at `/` \u2014 the only registration that exists in the field. On the SPA origin the `location /` static rule must keep resolving `out/service-worker.js` (it does today) and must not be shadowed by a new `/legacy/` rule; on the legacy origin FastAPI's route stays where it is.",
    "backend/main.py: move the legacy page routes (`/`, `/index.html`, `/login`, `/admin`, `/admin.html`) and the `StaticFiles` mount under a `/legacy` prefix, and gate them twice \u2014 on a `HIDEVIDEO_LEGACY_UI` env flag (the `HIDEVIDEO_*` / `== \"1\"` convention used in go/internal/config/config.go and engine/environment_policy.py, which is also where a local environment refuses flags it must not have) and on `user.is_admin` from the existing `get_optional_user`. Answer 404, not 403 and not a redirect, for everyone else: 404 matches backend/auth/page_filter.py's posture that a non-admin never even receives the HTML, and a redirect to `/` would loop once `/` is no longer the app on that origin.",
    "backend/main.py: leave `@app.get(\"/service-worker.js\")` at the root and OUTSIDE the flag. The tombstone has to answer even when the legacy UI is switched off \u2014 a browser holding the old registration is the case it exists for, and that browser has no idea the flag exists. No code change is needed there now that frontend/service-worker.js is the tombstone; the route serves the new bytes as-is. Its `Service-Worker-Allowed: /` header is now redundant (the script already sits at the root) but harmless.",
    "go/ (optional, and only if we want the SPA's link to hide itself): add `legacy_ui` to `/health/ready` alongside `direct_r2_upload` and `desktop_pairing`. Not required for the gate \u2014 the gate is FastAPI's \u2014 and I did not add the field to the `Readiness` type in webapp/src/lib/api.ts, because a client-side flag the server does not send is a comment pretending to be code."
  ],
  "open": [
    "The admin panel's link to /legacy/ is unconditional for admins. With no `legacy_ui` in `/health/ready`, an admin in an environment where the flag is off opens a new tab onto a 404. The panel says so in advance rather than letting it be a surprise, and an admin who sees the 404 has learned the true thing \u2014 but this is a rough edge that the readiness field above would remove.",
    "The Node tombstone suite is not wired into anything. Nothing in the repo runs `tests/*.js` \u2014 scripts/ci/ is the review router, and the Python suite runner does not pick up a .js file. It has to be added to CI (or to a `webapp` npm script) or it will rot; right now it only runs when someone types `node --test tests/test_service_worker_tombstone.js`.",
    "No browser has ever executed the tombstone. The one-reload property is the one I would most want a real browser for: it depends on the spec rule that a registration marked uninstalling is not matched for a new navigation. If that turns out to be wrong somewhere, the symptom is a reload loop, which the task rightly calls worse than a stale shell. A Playwright check \u2014 install the old worker, deploy the tombstone, assert exactly one reload and an empty CacheStorage \u2014 belongs in the parity suite the plan asks for and that still does not exist.",
    "Two copies of the tombstone is a real cost, accepted deliberately: two servers with two document roots, and the alternative (FastAPI serving webapp/public/) is a backend edit I was told not to make and a cross-directory dependency between two deploy units. The shared test suite is what keeps them honest.",
    "docs/plans/rebuild-spa-go-beam.md still lists both of these as outstanding in its \"Phase 3 leftovers\" paragraph, and still names `hidevideo-shell-v6` when the code had moved to `-v9`. I left the plan alone: the entry is only half true until the FastAPI and edge changes above land, and whoever lands them should write the log entry. The tombstone files name both cache versions so the discrepancy is not lost.",
    "`out/_headers` applies `default-src 'none'` to the worker script's own response, and a service worker inherits the CSP of its script. The tombstone makes no network requests at all, so it is unaffected \u2014 but a `fetch` added to that file later would be blocked with no obvious reason, so it is worth knowing."
  ]
}
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are working in /Users/user/hidevideo, on branch feat/deploy-tools. Read before you write.

THE HOUSE STYLE IS NOT OPTIONAL. This repository has a very distinctive voice and a reviewer
will reject code that does not match it. Study these files first and imitate them:
  webapp/src/lib/api.ts
  webapp/src/lib/upload.ts
  webapp/src/hooks/useUpload.ts
  webapp/src/app/upload/page.tsx
  webapp/src/components/ReferenceFacePicker.tsx
  webapp/src/app/job/page.tsx

Rules distilled from them:
- Comments explain WHY, in flowing prose sentences. The best ones name the alternative that was
  rejected and the failure it would have caused. The register, verbatim from the repo:
  "A plain link, not a fetch: the download is a navigation that the browser follows to the
  bucket, and the filename rides inside the signed URL because a redirect cannot set a header."
  and "Indeterminate while validating, because the wait has no measurable length; a bar that
  sits at 100% reads as stuck."
- Never write a comment that restates the code.
- Every exported function, component and type carries a doc comment in that voice.
- All user-facing copy is Brazilian Portuguese, matching the existing screens.
- Accessibility is not decoration here: role="status" / role="alert" on live regions, real
  <label for>, native <progress>, radios for single-valued choices (the codebase deliberately
  avoids <select> - see the choice-field pattern in webapp/src/components/ConfigForm.tsx).
- Styling goes in webapp/src/app/globals.css using the existing tokens and class vocabulary
  (.panel, .field, .actions, .notice, .notice.small, .error, .choices, .choice, button.primary,
  button.secondary, button.link, .button-link, .facts, .dropzone). Add new classes only when
  nothing existing fits, and match the file's terse one-line-rule style.
- A STRICT CSP applies to the deployed page: no inline styles, no inline event handlers, no
  style="" attributes. That is why the code uses a native <progress> instead of a div with a
  width. Do not introduce anything that needs 'unsafe-inline'.
- The bundle secret gate (webapp/scripts/check-bundle.mjs) refuses a build containing any of 42
  denied model or technique names. Never hardcode a model name, a module's real technique name,
  or any field label - the server describes the form, the client renders what it is handed.

HARD CONSTRAINTS
- Do NOT git commit, git add, or git stash. Leave your work in the working tree.
- Do NOT edit anything under go/, engine/, backend/, or deploy/local-edge/. Another workflow is
  editing those right now and you will collide. If your task needs an edge-routing change,
  DESCRIBE the exact change needed in your report instead of making it.
- Before you finish you MUST run, from /Users/user/hidevideo/webapp:
      npm run verify      (typecheck + next build + the bundle secret gate)
  and fix anything you broke. Report honestly if it still fails.
- The API is already built and is not yours to change. Read webapp/src/lib/api.ts and
  go/README.md's route table for what exists. If you need an endpoint that does not exist, say
  so in your report rather than inventing a client for it.


TASK: two related pieces of the cutover. Both are about clients that do not know the SPA exists.

Read first:
  docs/plans/rebuild-spa-go-beam.md  - search for "legacy" and for "hidevideo-shell-v6"; the
                                        plan says frontend/ moves to /legacy/ behind an admin
                                        flag and that a service-worker kill-switch is needed
  frontend/                           - the legacy UI. Find the service worker and the cache
                                        name hidevideo-shell-v6, and read how it is registered
                                        and what it caches
  backend/main.py                     - how the legacy pages are served today
  deploy/local-edge/nginx.conf         - the two origins, 8080 (legacy) and 8081 (SPA). READ IT
                                        BUT DO NOT EDIT IT - report the change instead.
  backend/auth/labels.py and the admin flag machinery - how an admin-only flag is expressed
                                        elsewhere in this codebase

PIECE ONE - the kill-switch. This is the more important of the two and the one with a real
failure mode: a browser that installed the legacy service worker will keep serving the cached
shell from hidevideo-shell-v6 after the cutover, so a user sees the old app indefinitely and no
amount of deploying fixes it. The standard remedy is a replacement service worker that
unregisters itself and deletes every cache, shipped at the SAME URL as the old one so the
browser's own update check fetches it. Build that. It must:
  - claim clients immediately (skipWaiting plus clients.claim) so it takes effect on the
    current page load rather than the next one
  - delete all caches, not just the one it knows the name of
  - unregister itself afterwards, so it does not linger as a no-op worker forever
  - force the open pages to reload once, and only once - a reload loop is worse than a stale
    shell
Write it so that a person reading it in a year understands it is a tombstone, not a feature.

PIECE TWO - the legacy UI behind a flag. The old UI stays reachable for comparison and as a
fallback, but not to everyone: an admin flag decides. Work out from the existing code the
cleanest way to express that given the legacy pages are served by FastAPI - and if the honest
answer is that the flag belongs in the Python app or in the edge rather than in the SPA, say so
and implement the part that is genuinely yours. Do not edit go/, backend/ or deploy/ - describe
what those need.

Also check: does anything in webapp/ register a service worker of its own? If it does not, say
so, because the absence is what makes the kill-switch safe.
````
