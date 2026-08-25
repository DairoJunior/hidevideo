# build the estimate and routing screen. The endpoint exists and nothing calls it

- **Group:** `spa-completion` (workflow run `wf_92ec4104-dfc`)
- **Agent id:** `a9b106acbf9544668`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 47
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_92ec4104-dfc/agent-a9b106acbf9544668.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

- `private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/patch_api.py`
- `webapp/src/hooks/useRouteRecommendation.ts`
- `webapp/src/components/ExecutionRoute.tsx`
- `private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/patch_page.py`
- `private/tmp/claude-501/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/scratchpad/patch_css.py`

## Verification it actually ran

```
cd /Users/user/hidevideo/webapp && npm run verify 2>&1 | tail -40
cd /Users/user/hidevideo/webapp && npm run lint 2>&1 | tail -20
```

## What it returned

```json
{
  "summary": "Built the estimate-and-routing surface for the SPA: typed clients for `GET /api/runtime/capabilities` and `POST /api/runtime/recommend`, a debounced hook that keeps the recommendation in step with the module and config, and a routing block on the process screen that renders the policy's reasons \u2014 including the 409 `routeConflict` from `POST /api/process`, which the SPA previously flattened into a bare error line.\n\nThree decisions shaped it. (1) The route is not a schema field \u2014 `/api/config-schema` never describes it \u2014 so `requestedRoute` is page state next to the upload id and is added to the process body as `execution_route` alongside `video_id` and `hide_mode` (jobconfig's table accepts `auto|local|cloud`). (2) All three route radios stay selectable, unlike the legacy screen which disabled \"Este computador\" as soon as a decision said local was unsupported: disabling it hid the very reasons that make the refusal actionable, so choosing it now produces the 409 refusal with the policy's sentences, and only then is \"Processar\" disabled (a refusal will be refused again server-side). Submit is deliberately *not* disabled while a recommendation is in flight \u2014 the 400 ms debounce makes that true for a moment after every keystroke, and `/api/process` re-evaluates the same policy anyway. (3) `asRouteConflict` shape-checks the 409 body rather than trusting the status, because 409 is also how a full queue, an unverified upload and an unembedded reference face answer; a quota error rendered as a routing decision would show an empty reasons list.\n\nThe recommendation hook holds one state object so \"loading\" and \"no stale decision\" are the same render: the previous answer is dropped before the new request is fired, never when it lands. Its key includes a JSON fingerprint of the config values (a fingerprint, not the object, since `values` is rebuilt on every render), with the debounce comment naming the cost of not having one \u2014 a session lookup plus a policy evaluation per keystroke, and a panel blinking back to \"analisando\" between letters. Capabilities are rendered as a collapsed `<details>` of what the client declares (all absences from a browser), which is what makes \"acelerador compat\u00edvel n\u00e3o foi detectado\" explicable; the report's `models`/`encoders` lists are typed but never rendered, since those are names.\n\nHouse style observed: WHY-comments naming the rejected alternative, doc comments on every export, Brazilian Portuguese copy, radios in the existing `.choice-field`/`.choices` vocabulary, `role=\"status\"` on a single live region (two would announce the wait and the answer as unrelated events) and `role=\"alert\"` on refusals, no inline styles, and the reasons rendered exactly as the server wrote them.",
  "files": [
    "/Users/user/hidevideo/webapp/src/lib/api.ts",
    "/Users/user/hidevideo/webapp/src/hooks/useRouteRecommendation.ts",
    "/Users/user/hidevideo/webapp/src/components/ExecutionRoute.tsx",
    "/Users/user/hidevideo/webapp/src/app/process/page.tsx",
    "/Users/user/hidevideo/webapp/src/app/globals.css"
  ],
  "verification": "Ran `npm run verify` from /Users/user/hidevideo/webapp \u2014 passed end to end: `tsc --noEmit` clean under the repo's strict settings (`exactOptionalPropertyTypes`, `noUncheckedIndexedAccess`), `next build` produced all 9 static pages, `emit-headers` reported \"10 pages, 9 inline script hashes, bucket same-origin only\", and the secret gate reported \"check-bundle: 60 files scanned, 42 names, none present\". Nothing failed.\n\n`npm run lint` does NOT work in this repo and I did not fix it: `next lint` was removed in Next 16 and the script now errors with \"Invalid project directory provided, no such directory: /Users/user/hidevideo/webapp/lint\". That is pre-existing and unrelated to this change.\n\nTypes were read field for field out of the Go source, not guessed: `Decision` (`policy_version`, `requested_route`, `selected_route`, `local_supported`, `reasons`) from go/internal/execpolicy/execpolicy.go; `routeConflict` (`message`, `decision`) inside `detailEnvelope`'s `detail` from go/internal/httpapi/process.go; the request body (`module_id`, `requested_route`) and the capability report's ten keys from go/internal/httpapi/runtime.go. No runtime exercise of the endpoints: I did not start the Go control plane, so the wiring is verified by types and by the contract in the Go source, not by a live request.",
  "edge_changes_needed": [],
  "open": [
    "No edge change is needed \u2014 deploy/local-edge/nginx.conf already proxies `location /api/runtime/` to the Go control plane in the split-origin block, and the same-origin block routes all of `/api/` there, so both new calls reach Go as-is. I did not touch anything under deploy/.",
    "No automated test covers the new code: the webapp has no test runner (package.json has only dev/build/typecheck/lint/verify), and tests/test_execution_routing_frontend.js exercises frontend/js/execution-routing.js, the legacy module, which I left untouched. If you want SPA parity tests, they need a runner added to webapp first \u2014 worth doing for `asRouteConflict` in particular, since its shape check is what keeps a quota 409 from rendering as a routing decision.",
    "Observation for whoever owns go/ (I did not edit it): the 422 in go/internal/httpapi/runtime.go says `module_id must be one of hide_video_1-4 or hide_image_1-2`, but `execpolicy.KnownModule` also accepts `hide_video_5`, so the message understates what the endpoint takes. The client's `ModuleId` union includes hide_video_5 and sends it, which the endpoint accepts; only the error text is stale.",
    "The desktop-only half of the policy is unreachable from this screen by design: this origin's `/api/runtime/capabilities` always answers the web report, so `local_supported` is always false and `selected_route` is never `local` here. `describeRoute` and the decision line handle `local` anyway, because the same screens run inside the desktop client where that answer is real \u2014 but nothing in this build can show it.",
    "The capability `<details>` fails silently if `/api/runtime/capabilities` errors (the block simply does not render). That is deliberate \u2014 it is an explanation, not the decision \u2014 but it means a broken capabilities route is invisible on this screen."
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


TASK: build the estimate and routing screen. The endpoint exists and nothing calls it.

Read first:
  go/internal/httpapi/runtime.go        - GET /api/runtime/capabilities and
                                          POST /api/runtime/recommend: their real request and
                                          response shapes. This is the contract.
  go/internal/execpolicy/execpolicy.go  - the Decision the recommendation is built from:
                                          RequestedRoute, SelectedRoute, PolicyVersion, Reasons
  go/internal/httpapi/process.go        - handleProcess returns execution_route and
                                          execution_reasons, and answers 409 with a
                                          routeConflict object when a module cannot run where
                                          it was asked to. The SPA has to render that 409.
  frontend/js/execution-routing.js      - the legacy UI's version, which reads
                                          data.detail.message. This is the parity target.
  tests/test_execution_routing_api.py and tests/test_execution_routing_frontend.js
  webapp/src/app/process/page.tsx        - where the config form lives now, and where this has
                                          to fit
  webapp/src/lib/api.ts                  - add the client methods here

What the screen is for: before paying for a GPU container, tell the person where the job will
run and why, and refuse clearly when this machine cannot run the module safely. The Reasons
array is the interesting part - it is the policy explaining itself, and rendering it is what
makes a refusal actionable instead of mysterious.

Requirements:
- Add typed clients for both runtime endpoints to webapp/src/lib/api.ts, matching the Go
  structs field for field. Do not guess a field name; read the Go source.
- Show the recommendation in the processing flow before the job is submitted, and keep it
  honest when it changes: the recommendation depends on the module and the config, so it must
  refresh when those change, and must not show a stale answer while a new one is loading.
- Render the 409 routeConflict from POST /api/process properly - message plus the decision's
  reasons - rather than as a bare error string. This is the case the legacy UI handles and the
  SPA currently does not.
- Do not leak a real model or technique name into the bundle; the reasons come from the server
  and are rendered as given. Check that check-bundle.mjs still passes, which is exactly the
  gate that catches this.
- Debounce or otherwise avoid firing a recommendation request on every keystroke of the config
  form, and say in a comment what the cost of not doing so would be.
````
