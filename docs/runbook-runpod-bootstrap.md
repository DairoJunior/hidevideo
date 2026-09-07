# Runbook — bootstrapping the Runpod worker tier

The one-time console work that has never been done, written out step by step.
`deploy/runpod/README.md` and `docs/runbook-runpod.html` both describe this tier
as if it exists and defer the setup to "create the endpoints exactly as listed in
`deploy/runpod/deployments.py`". This file is that list, expanded into something
you can work through in the console, plus what to do given that none of it is
there yet. `deployments.py` stays the source of truth — if it and this file ever
disagree, the manifest wins and this file is stale.

**Status when this was written (7 Sep 2026):** the Runpod account has zero
endpoints. `GET https://rest.runpod.io/v1/endpoints` with the production key in
`HIDEVIDEO_WORKER_API_TOKEN` returns `200 []`. All six `HIDEVIDEO_WORKER_URL_*`
secrets are set on Fly and every one points at an endpoint id that does not
exist, so the control plane gets `404 {"detail":"endpoint not found"}` on every
dispatch. `.github/workflows/deploy.yml` — the only thing that builds the worker
images and rolls the endpoints — has never run.

The visible symptom is an upload that reaches R2 and then never gets a verdict:
"A verificação do arquivo demorou demais." The client polls for 5 minutes
(`VALIDATION_TIMEOUT_MS`) and the reconciler re-requests validation every few
minutes forever. `validate` is only the first pool you hit — `cpu`, `cuda`,
`whisper`, `media-cpu` and `media-cuda` are equally absent, so no job of any
kind can run until this is finished.

## Before you start

- [ ] Billing added at <https://www.runpod.io/console/user/billing>. Nothing
      below can be created without it.
- [ ] A GitHub fine-grained token with **`read:packages` only**, for pulling
      `ghcr.io/dairojunior/*`. Add it under Container Registry Auth at
      <https://www.runpod.io/console/user/settings>. Keep this token in Runpod;
      it never goes into GitHub Actions.
- [ ] A Runpod API key that can update templates and endpoints. This becomes the
      `RUNPOD_DEPLOY_API_KEY` GitHub secret.
- [ ] Decide whether `HIDEVIDEO_WORKER_API_TOKEN` (the key Fly uses to *invoke*)
      stays the same key or becomes a narrower invocation-only key. It is
      already set on Fly and already valid — you are not required to change it.

## The ordering trap

Templates need an image reference, but the images do not exist yet, and the
workflow that builds them (`deploy.yml`) needs the endpoint ids that do not
exist yet either. Do not try to break this by hand-building images.

Create the templates pointing at the image name they will eventually have:

```
ghcr.io/dairojunior/hidevideo-worker-<profile>:bootstrap
```

The endpoints will not be able to start a worker until a real image exists, and
that is fine — they only need to *exist* so you can capture their ids. The first
signed deploy tag builds the three real SHA-tagged images and `deploy.py`
repoints every template at them.

## 1. Network volumes

Three, all in datacenter **`US-GA-2`**, all **20 GB**, mounted at
**`/runpod-volume`**. They are disposable model caches — R2 is the source of
truth — so losing one costs a re-download, not data.

- [ ] `hidevideo-models-cpu`
- [ ] `hidevideo-models-cuda`
- [ ] `hidevideo-models-whisper`

Three of the six endpoints attach no volume at all. See the table.

## 2. Six templates

Six, not three. The three image profiles are reused, but each endpoint needs its
own `HIDEVIDEO_WORKER_TARGET`, and that value lives on the template — so a
template shared by two endpoints with different targets would route one of them
wrong. Clone rather than share.

On every template:

| Setting | Value |
| --- | --- |
| Container disk | `50` GB |
| Volume in GB | `0` (the network volume is attached at the endpoint) |
| Volume mount path | `/runpod-volume` |
| Docker entrypoint / start command | leave both empty |
| Public | no |

### Runtime environment — on every template

All seven, from `RUNTIME_ENV` in `deploy/runpod/deployments.py`. A container that
cannot resolve any of them refuses to start rather than reporting itself ready.

| Variable | Value |
| --- | --- |
| `R2_ENDPOINT_URL` | `https://d3bc586cacbb653ce326eec4c213ba02.r2.cloudflarestorage.com` |
| `R2_BUCKET` | `hidevideo-media` |
| `R2_ACCESS_KEY_ID` | same value as the Fly secret |
| `R2_SECRET_ACCESS_KEY` | same value as the Fly secret |
| `HIDEVIDEO_API_BASE_URL` | `https://hidevideo-api.fly.dev` |
| `HIDEVIDEO_INTERNAL_API_TOKEN` | same value as the Fly secret |
| `HIDEVIDEO_MODEL_RELEASE` | `2026.08.22.1` |

Plus, per template, `HIDEVIDEO_WORKER_TARGET` set to that endpoint's target from
the table below.

Three of these deserve a note:

**`HIDEVIDEO_API_BASE_URL` is the Fly hostname, never `hidevideo.pro`.** Workers
call back to `/internal/*`, and those paths are deliberately not published at
the edge — a worker pointed at the public hostname gets Cloudflare's 404 page
and every job dies silently at the callback. This is why `/internal/*` keeps
`HIDEVIDEO_INTERNAL_API_TOKEN` as its own control.

**`HIDEVIDEO_MODEL_RELEASE` has no default and must not get one.** `2026.08.22.1`
is the `release` field in `packaging/model_manifest.json`. It is compared against
what the API reports as active; the comparison exists precisely because the image
and the release are set independently. Unset, a worker fails its readiness gate
with `active_release_mismatch`, which reads like a bad image and sends you
rebuilding something that was fine.

**No database credential goes on a worker, ever.** Workers reach state through
`/internal/*` and nothing else.

## 3. Six endpoints

Every endpoint: **min workers `0`**, FlashBoot **on**, scaler
`REQUEST_COUNT` with value `1`. These match what `deploy.py` will PATCH, so
setting them now means the first deploy changes nothing unexpectedly.

| Target | Endpoint name | Profile | Max workers | Execution timeout | Idle | Network volume |
| --- | --- | --- | --- | --- | --- | --- |
| `validate` | `hidevideo-validate-upload` | cpu | 8 | 300000 ms (5 min) | 30 s | *none* |
| `cpu` | `hidevideo-process-cpu` | cpu | 8 | 600000 ms (10 min) | 10 s | `hidevideo-models-cpu` |
| `media-cpu` | `hidevideo-media-cpu` | cpu | 8 | 900000 ms (15 min) | 30 s | *none* |
| `cuda` | `hidevideo-process-cuda` | cuda | 3 | 1800000 ms (30 min) | 10 s | `hidevideo-models-cuda` |
| `media-cuda` | `hidevideo-media-cuda` | cuda | 1 | 300000 ms (5 min) | 10 s | `hidevideo-models-cuda` |
| `whisper` | `hidevideo-process-whisper` | whisper | 1 | 1800000 ms (30 min) | 10 s | `hidevideo-models-whisper` |

Hardware, by profile:

- **cpu** (`validate`, `cpu`, `media-cpu`) — CPU flavor `cpu3c`, 2 vCPU.
- **cuda / whisper** — 1 GPU, minimum CUDA `12.4`, with these fallbacks selected
  in this order: `NVIDIA GeForce RTX 4090`, `NVIDIA RTX A5000`,
  `NVIDIA GeForce RTX 3090`, `NVIDIA L4`.

`validate` is the one to create first if you want the upload path working before
the rest. It is CPU-only, needs no volume, and is what unblocks the error you are
currently seeing.

## 4. Wire the ids back

Each endpoint's invoke URL is `https://api.runpod.ai/v2/<endpoint-id>/run`.

- [ ] Update the six Fly secrets with the real ids:

```sh
fly secrets set -a hidevideo-api \
  HIDEVIDEO_WORKER_URL_VALIDATE="https://api.runpod.ai/v2/<validate-id>/run" \
  HIDEVIDEO_WORKER_URL_CPU="https://api.runpod.ai/v2/<cpu-id>/run" \
  HIDEVIDEO_WORKER_URL_MEDIA_CPU="https://api.runpod.ai/v2/<media-cpu-id>/run" \
  HIDEVIDEO_WORKER_URL_CUDA="https://api.runpod.ai/v2/<cuda-id>/run" \
  HIDEVIDEO_WORKER_URL_MEDIA_CUDA="https://api.runpod.ai/v2/<media-cuda-id>/run" \
  HIDEVIDEO_WORKER_URL_WHISPER="https://api.runpod.ai/v2/<whisper-id>/run"
```

Setting secrets restarts the machine. Watch for
`"dispatching to the task queue"` with all six pools in `fly logs`.

- [ ] Add the two GitHub production secrets:
  - `RUNPOD_DEPLOY_API_KEY` — the management key from the prerequisites.
  - `RUNPOD_DEPLOYMENT_IDS` — JSON keyed by all six targets. Missing any one of
    them makes `deploy.py` exit before it touches anything.

```json
{
  "cpu":        {"template_id":"…","endpoint_id":"…"},
  "cuda":       {"template_id":"…","endpoint_id":"…"},
  "whisper":    {"template_id":"…","endpoint_id":"…"},
  "validate":   {"template_id":"…","endpoint_id":"…"},
  "media-cpu":  {"template_id":"…","endpoint_id":"…"},
  "media-cuda": {"template_id":"…","endpoint_id":"…"}
}
```

Dry-run it before trusting it — this prints the payload and changes nothing:

```sh
RUNPOD_DEPLOYMENT_IDS='…' python deploy/runpod/deploy.py --sha "$(git rev-parse HEAD)"
```

## 5. First real deploy

`deploy.yml` runs only from an annotated, GitHub-verified-signed `deploy-*` tag
whose commit is already on `master`. All three conditions are checked. This has
never been exercised, so expect to debug the gate itself.

It needs PR #15 merged first.

```sh
git switch master
git pull --ff-only origin master
git tag -s deploy-2026-09-07.1 -m "Deploy 2026-09-07.1"
git push origin deploy-2026-09-07.1
```

Order: release gate → Alembic to head → build and push the three SHA-tagged
images and repoint Runpod → Fly → edge.

Two things a local `fly deploy` never did and this will: run migrations, and
touch the worker tier.

## 6. Verify

- [ ] `fly logs -a hidevideo-api` shows `dispatching to the task queue` listing
      all six pools, and no `endpoint not found`.
- [ ] Upload a small file through <https://hidevideo.pro/upload/>. In the Runpod
      console the `validate` request should move queued → running, and the
      upload should reach `available` rather than timing out.
- [ ] The two uploads already stuck in `uploaded_unverified`
      (`a2ad5cfe-9ac0-43e7-9754-43a7bc26f2ad`,
      `2f6b57db-335d-4058-a06b-7bd4396d58ca`) should be picked up by the
      reconciler's sweep on its own, without anyone touching them.
- [ ] `/health/ready` still reports `ready: true`.
- [ ] Run a real job to exercise a GPU pool. `validate` passing only proves the
      CPU profile works.

## Watch out for

**`deploy.py`'s template update sends no `env` key.** Its payload is
`imageName`, `name`, `isPublic`, `containerDiskInGb`, `dockerEntrypoint`,
`dockerStartCmd`, `volumeInGb`, `volumeMountPath` — the runtime environment you
set in the console is not in it. Whether `POST templates/{id}/update` merges or
replaces decides whether your seven variables survive the first deploy. I have
not verified which; check one template's environment in the console immediately
after the first `deploy.yml` run, before concluding the deploy succeeded.

**Rollback is a new signed tag at the previous good commit**, not a hand-edit of
endpoint images. Editing by hand is for containing an incident and nothing else.

**The chunked upload fallback will not save you.** If R2 returns a maintenance
503, `webapp/src/lib/upload.ts` falls back to `/api/uploads/start`, which Go
never implemented and which no origin serves. That path is dead in production
and is a separate thing to fix.
