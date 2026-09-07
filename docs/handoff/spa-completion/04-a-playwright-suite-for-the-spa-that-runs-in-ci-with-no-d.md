# a Playwright suite for the SPA that runs in CI with no database, no bucket and no Beam

- **Group:** `spa-completion` (workflow run `wf_92ec4104-dfc`)
- **Agent id:** `ab69e49256233a746`
- **State when the workflow was stopped:** INTERRUPTED — did not return
- **Assistant turns:** 97
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_92ec4104-dfc/agent-ab69e49256233a746.jsonl`
- **Superseded attempts** (same task, retried): `ac25b35d20823562b`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `webapp/e2e/support/api.ts`
- `webapp/playwright.config.ts`
- `tmp/probe.spec.ts`
- `e2e/zz-probe.spec.ts`
- `webapp/e2e/support/routes.ts`
- `webapp/e2e/support/strict.ts`
- `webapp/e2e/support/screen.ts`
- `webapp/e2e/job.spec.ts`
- `webapp/e2e/admin.spec.ts`

## Verification it actually ran

```
cd /Users/user/hidevideo/webapp && git stash list >/dev/null; cp ../deploy/local-edge/spa-headers.inc /tmp/spa-headers.inc.before 2>/dev/null && echo "saved baseline"; npm run build 2>&1 | tail -30
cd /Users/user/hidevideo/webapp && npm run build 2>&1 | tail -25 && echo "=== headers diff ===" && diff /tmp/spa-headers.inc.before ../deploy/local-edge/spa-headers.inc && echo "(identical)" && echo "=== out ===" && ls o
```

## What it returned

_Nothing — interrupted before returning. Its work is whatever is in the files above plus its transcript._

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


TASK: a Playwright suite for the SPA that runs in CI with no database, no bucket and no Beam.

Why this exists, in the plan's own words: a missing mime.types once meant the SPA could not
boot in a browser AT ALL while every status-code check passed, because all the verification was
curl and node driving the API modules directly. Nothing that checks a status code can see that.
This suite's first job is therefore the dumbest and most valuable one: prove each screen
actually renders and is interactive in a real browser.

Read first:
  webapp/package.json              - the existing scripts; verify = typecheck + build + gate
  webapp/next.config.ts            - the static export configuration
  webapp/scripts/emit-headers.mjs  - what the deployed headers are, including the CSP
  every screen under webapp/src/app/ - sign-in, the module list, upload, process, job, admin,
                                     desktop/authorize
  webapp/src/lib/api.ts            - every endpoint the screens call, so you know what to stub

Design constraints:
- No backend. Serve the static export (webapp/out) and intercept every /api and /health request
  with Playwright's routing, returning fixtures. That makes the suite hermetic and fast, and it
  is the only way it can run in CI today, since nothing is deployed yet.
- Because it is hermetic, be explicit in a comment about what it therefore CANNOT catch: a real
  API contract change. Pair it with a note that the fixtures are the client's belief about the
  contract, and that they have to be regenerated from the Go handlers when those change. If
  there is a cheap way to tie a fixture to the Go source, propose it.
- Cover, at minimum: the login screen submits and handles both a success and a 2FA challenge;
  an unauthenticated visit to a protected screen redirects to login; the module list renders
  only granted modules; the upload screen's drop zone accepts a file and shows progress
  through to the validating phase; the config form renders a schema the server described,
  including a conditional field appearing when its condition is met; the job screen shows
  progress and then the comparison and download; the admin screen is refused for a
  non-admin; the desktop authorize screen requires an explicit confirmation click and does not
  act on load.
- Assert the CSP is not violated: fail a test if the browser reports a CSP violation or a
  console error. That is the check that would have caught the mime.types incident.
- Add a script to webapp/package.json (e.g. "e2e") and wire it so CI can run it. Do NOT edit
  .github/workflows/ - another workflow owns that file right now. Describe the CI step needed
  in your report instead.
- Install Playwright as a devDependency in webapp/. If npm install is unavailable or the browser
  download fails in this environment, still write the complete suite and config, and say
  plainly in your verification field that you could not execute it.

Keep the specs readable: each test name states the invariant, each spec file covers one screen.
````
