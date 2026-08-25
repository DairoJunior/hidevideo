# batch upload, up to 20 files at once

- **Group:** `spa-completion` (workflow run `wf_92ec4104-dfc`)
- **Agent id:** `a6f99f045fd613025`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 40
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_92ec4104-dfc/agent-a6f99f045fd613025.jsonl`
- **Superseded attempts** (same task, retried): `a327d5a836cb86bd6`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `webapp/src/hooks/useBatchUpload.ts`

## Verification it actually ran

```
cd /Users/user/hidevideo/webapp && npm run verify 2>&1 | tail -40
cd /Users/user/hidevideo/webapp && npm run lint 2>&1 | tail -20
```

## What it returned

```json
{
  "summary": "Batch upload (up to 20 files) on the /upload screen, as a new `useBatchUpload` hook plus a batch panel in the existing page. Note: I found this work already substantially present in the working tree from an earlier pass of the same task (webapp/src/hooks/useBatchUpload.ts was untracked, page.tsx/globals.css/useUpload.ts/upload.ts modified); I verified every load-bearing claim in it against the sources, fixed one quota leak, and ran the required verification.\n\nThe three decisions that shaped it:\n\n1. Concurrency is 2, and the quota decides it, not bandwidth. `HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER` defaults to 3 (go/internal/config/config.go:316) and `uploads.Store.ReserveMultipart` (go/internal/uploads/uploads.go:250) refuses past it with `ErrTooManyIncomplete` \u2014 a 400 about the account, not about the file that happened to ask. Twenty at once would earn seventeen of those; three sits exactly on the ceiling so a second tab pushes the batch over. Two leaves a slot spare, and it matches the legacy page's `runBounded(indexes, 2, \u2026)` that tests/test_batch_limit_frontend.py pins. The direct transport already runs up to six parts per file, so two files is already a dozen PUTs in flight.\n\n2. Partial failure is per file. Each item carries its own status/progress/error; `runOne` never rejects, so a `.txt` in the selection is refused on its own card and the pool moves on. The list lives in a ref mirrored into state, because a pool of workers writing through `items` would have each closure overwrite the other nineteen files' progress with its stale snapshot. A file that fails has its reservation released immediately rather than left resumable \u2014 five abandoned reservations in a batch of twenty is the whole quota, and every later file then fails for a reason nothing on screen explains.\n\n3. There is no batch-wide \"Processar\", because `POST /api/process` takes `video_id` (go/internal/httpapi/process.go:121) \u2014 one upload per request. A batch button could only fan out into twenty billable jobs from a screen that never showed the config form, with no way to report the eleventh being refused after ten were already running. Each finished card links into `/process/?upload=<id>` instead, which is the legacy batch's shape (action per finished card) and the parity target the download test describes. A batch-wide run belongs behind an endpoint that can accept a batch. Similarly no per-file \"Compactar\": it is one more ffmpeg worker task per upload whose whole value is the sentence it returns (\"nothing to save\"), and twenty of them would queue into the same cpu pool as exports and reference faces while doubling the states a card can be in, at the moment this screen's only job is to say which files landed. The single-file flow still offers it.\n\nThe limit is 20 with the legacy wording carried over verbatim: `M\u00e1ximo de 20 v\u00eddeos por vez. Voc\u00ea selecionou N.` (frontend/js/upload.js:155), excess dropped and the rest kept, exactly as the legacy `files.slice(0, MAX_BATCH_SIZE)` did. The refusal sentence sits outside the picker branch so it outlives the panel that replaces it. One drop zone with `multiple` handles one file or many \u2014 the count of the selection picks the shape, no mode switch. Unmount aborts every transfer and releases every open reservation; so does Cancelar.\n\nMy one substantive change this pass: `onStarted` in `runOne` now releases a reservation that is handed over after the abort has already swept. `uploadFile` throws on the aborted signal immediately after, and the catch looks the upload up in the `opened` map and would find nothing \u2014 so dropping twenty files and pressing Cancelar could leak quota slots through that window.",
  "files": [
    "/Users/user/hidevideo/webapp/src/hooks/useBatchUpload.ts",
    "/Users/user/hidevideo/webapp/src/app/upload/page.tsx",
    "/Users/user/hidevideo/webapp/src/app/globals.css",
    "/Users/user/hidevideo/webapp/src/hooks/useUpload.ts",
    "/Users/user/hidevideo/webapp/src/lib/upload.ts"
  ],
  "verification": "Ran `npm run verify` from /Users/user/hidevideo/webapp \u2014 passed: `tsc --noEmit` clean, `next build` compiled and prerendered all 9 routes including /upload, `emit-headers: 10 pages, 9 inline script hashes, bucket same-origin only`, `check-bundle: 60 files scanned, 42 names, none present`.\n\nAlso checked by hand: no `style=` attribute and no inline handler introduced (the bars are native `<progress>`, indeterminate while validating); every CSS class the page uses exists in globals.css (.batch/.batch-item/.batch-name added there, .dropzone-label and .file-input already present); the batch's live region is a single `role=\"status\"` carrying the counts rather than twenty simultaneous `role=\"alert\"` announcements.\n\nClaims in the comments were checked against the real sources, not memory: MAX_BATCH_SIZE = 20 and the refusal string (frontend/js/upload.js:6,155), `runBounded(indexes, 2` (frontend/js/upload.js:308), defaultMaxIncomplete = 3 (go/internal/config/config.go:316), ErrTooManyIncomplete \u2192 400 (go/internal/uploads/uploads.go:49,250 and go/internal/httpapi/multipart.go:272), `config.String(\"video_id\")` (go/internal/httpapi/process.go:121).\n\n`npm run lint` fails repo-wide and not because of me: the script is `next lint`, which Next 16.3 no longer provides (\"Invalid project directory provided, no such directory: webapp/lint\"). Pre-existing; I did not touch package.json. Nothing was committed, added or stashed \u2014 all changes are in the working tree.",
  "edge_changes_needed": [],
  "open": [
    "No automated test covers the new batch behaviour. The repo's batch tests (tests/test_batch_limit_frontend.py, tests/test_batch_card_download_frontend.py) assert on the text of frontend/js/*.js by grep, so a webapp equivalent would have to grep webapp/src or the SPA would need a real test runner, which it does not have. If a source-grep parity test is wanted, `const MAX_BATCH_SIZE = 20;` and `const CONCURRENCY = 2;` in webapp/src/hooks/useBatchUpload.ts are the lines to pin.",
    "A batch-wide run is deliberately absent and needs API work first: POST /api/process takes a single video_id, so a real 'process all with this config' needs either an endpoint that accepts many upload ids or a batch-process screen that owns the fan-out, its own partial-failure reporting, and the billing consequences of queueing twenty jobs from one click. I did not invent either.",
    "The legacy per-card download in tests/test_batch_card_download_frontend.py is a job export (/api/export/{job_id}); a batch card here has an upload, not a job, so there is nothing to download until each file has been processed. Full parity with that card belongs to whatever screen owns batch jobs.",
    "The single-file hook has the same post-abort onStarted window I closed in the batch hook (useUpload's cancel reads `opened.current`, which is still null if the start response lands after the abort). One leaked reservation out of a quota of three is worth fixing, but it is outside this task's blast radius and I left useUpload's flow alone apart from the shared-helper extraction that was already in the tree.",
    "Per-file duplicate detection is not done: dropping the same file twice gives two cards and two reservations. The server's idempotency key is derived from the file fingerprint, so the second one resumes into the first \u2014 worth a look if it turns out users do it, but I did not want to guess a dedupe rule."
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


TASK: batch upload, up to 20 files at once.

Read first:
  webapp/src/app/upload/page.tsx   - the single-file screen, including the CompressPanel that
                                     was just added and the drop zone
  webapp/src/hooks/useUpload.ts    - one upload at a time, as screen state
  webapp/src/lib/upload.ts         - uploadFile, abortUpload, describeFile, UnsupportedFile,
                                     UploadProgress, UploadResult, formatBytes, and the
                                     validation wait
  webapp/src/lib/api.ts            - the multipart client
  docs/plans/rebuild-spa-go-beam.md - search for "Batch upload" and for the batch tests
  tests/test_batch_limit_frontend.py and tests/test_batch_card_download_frontend.py -
                                     the legacy UI's batch behaviour, which is the parity
                                     target for the limit and the per-card download
  frontend/js/upload.js            - how the legacy page did it

The limit is 20 and it is not arbitrary - find where the legacy code and the tests enforce it
and match that number and its refusal wording rather than picking your own.

Design decisions you have to make deliberately, and explain in comments:
- Concurrency. Uploading 20 files at once will not go faster than uploading a few at a time and
  will make every one of them slow; the API also has a per-account incomplete-upload quota
  (see uploads.Limits / MaxIncompletePerUser in the Go store, and the
  ErrTooManyIncomplete refusal). Pick a small concurrency window, say what it is, and say why
  exceeding the quota is the failure you are avoiding.
- Partial failure. One file rejected by validation must not lose the other nineteen. Each file
  keeps its own state and its own error, and the screen must make it obvious which ones
  succeeded.
- Leaving the screen. useUpload already aborts on unmount and releases the server-side upload;
  whatever you build must do the same for every file in flight, or the account's quota fills
  up with abandoned reservations.
- What happens next. The single-file flow navigates to /process/?upload=<id>. A batch has many
  ids. Decide what the batch's "Processar" means - the honest options are one job per file with
  the same config, or nothing at all until a batch-process screen exists. Read whether
  POST /api/process can even take more than one upload (it cannot - it takes video_id) and let
  that decide it. Do not invent an endpoint.

Build it as a new hook (webapp/src/hooks/useBatchUpload.ts) plus whatever the upload screen
needs, keeping the existing single-file path working - the drop zone should accept one file or
many without the user choosing a mode first.

Compression: the CompressPanel currently offers itself for a single finished video upload.
Decide whether it belongs per-file in a batch and say why.
````
