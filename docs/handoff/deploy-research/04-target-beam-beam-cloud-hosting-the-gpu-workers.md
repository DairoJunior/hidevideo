# TARGET: Beam (beam.cloud), hosting the GPU workers.

- **Group:** `deploy-research` (workflow run `wf_cf827926-25f`)
- **Agent id:** `a710c90cc7d54341f`
- **State when the workflow was stopped:** completed
- **Assistant turns:** 130
- **Full transcript:** `/Users/user/.claude/projects/-Users-user-hidevideo/a3b104ab-8d29-4c02-8126-c40ef5af133b/subagents/workflows/wf_cf827926-25f/agent-a710c90cc7d54341f.jsonl`

## Files it appears to have written

_Inferred from its shell commands and edit calls — these agents wrote through heredocs, so this is a good approximation rather than an authoritative list._

_None. Either a read-only lens (review or verification), or interrupted before writing._

## What it returned

```json
{
  "target": "Beam (beam.cloud) \u2014 six Python/PyTorch @task_queue deployments across cpu / cuda(RTX4090) / whisper profiles, invoked over HTTP by the Go control plane. Verified 2026-08-25 against docs.beam.cloud (the v2 docs, fetched as raw `.md`), www.beam.cloud/pricing, and the open-source engine/SDK the platform is built on (github.com/beam-cloud/beta9, `main`). Where the prose docs and the shipped code disagree I say so and give both.",
  "facts": [
    {
      "claim": "@task_queue's current full parameter list (authoritative: SDK source, not the docs page)",
      "detail": "TaskQueue.__init__(app=\"\", cpu=1.0, memory=128, gpu=GpuType.NoGPU, gpu_count=0, image=Image(), timeout=3600, retries=3, workers=1, keep_warm_seconds=10, max_pending_tasks=100, on_start=None, on_deploy=None, callback_url=None, volumes=None, disks=None, secrets=None, env={}, name=None, authorized=True, autoscaler=QueueDepthAutoscaler(), task_policy=TaskPolicy(), checkpoint_enabled=False, retry_for=None, pricing=None, inputs=None, outputs=None, pool=None, allow_marketplace=False). cpu: Union[int,float,str]; memory: Union[int,str] (MiB int or \"16Gi\"); gpu: str or List[str] (list = priority order).",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/taskqueue.py"
    },
    {
      "claim": "Every parameter this repo uses is current \u2014 none renamed or removed",
      "detail": "app \u2705, cpu \u2705, memory \u2705 (\"4Gi\"/\"8Gi\"/\"16Gi\" strings valid), gpu \u2705, gpu_count \u2705, image \u2705, volumes \u2705, on_start \u2705, autoscaler \u2705, keep_warm_seconds \u2705, timeout \u2705, retries \u2705. QueueDepthAutoscaler(max_containers=\u2026, tasks_per_container=\u2026, min_containers=\u2026) \u2014 all three field names current (dataclass Autoscaler: max_containers=1, tasks_per_container=1, min_containers=0 defaults). The py-sdk reference page documents a ParamField named `max_tasks_per_container` \u2014 that name does NOT exist in the SDK; ignore it, `tasks_per_container` is correct (and is what the deployed stub config echoes back).",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/type.py"
    },
    {
      "claim": "timeout default is 3600s, not the 180s the docs page states",
      "detail": "SDK: `timeout: int = 3600`; -1 disables. The py-sdk page's Task Queue section says default 180 \u2014 stale (180s is the *endpoint* request ceiling, which is why long work belongs in a task queue). task_policy=TaskPolicy(max_retries, timeout, ttl) overrides timeout/retries only when non-zero: `TaskPolicy(max_retries=task_policy.max_retries or retries, timeout=task_policy.timeout or timeout, ttl=task_policy.ttl)`.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/base/runner.py"
    },
    {
      "claim": "on_start is shipped to the container as the STRING \"module:function.__name__\" and re-imported there \u2014 a closure cannot work",
      "detail": "SDK: `_map_callable_to_attr` sets on_start = f\"{module_path}:{func.__name__}\" (module path = os.path.relpath(module.__file__).replace('/', '.')). Runner: `module, func = func.split(\":\"); target_module = importlib.import_module(module); method = getattr(target_module, func); result = method()`, and `except BaseException: raise RunnerException()`. A factory-returned closure resolves to `engine.beam_app:_start`, which is not a module attribute \u2192 AttributeError \u2192 RunnerException \u2192 the container dies before claiming any task.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/runner/common.py"
    },
    {
      "claim": "Deploy commands",
      "detail": "One handler per invocation: `beam deploy [FILE:FUNCTION] --name [APP-NAME]` (alias `beam deploy create \u2026`). Useful flags: `--name/-n`, `--url-type host|path`, `--json` (machine-readable result), `--replicas N`, `--rollout auto|blue-green|replace`, `--context/-c PROFILE`. List: `beam deployment list` (columns ID, Name, Active, Version, Created At, Updated At, Stub Name, Workspace Name; also `--filter`, `--limit`, `--format`). Also `beam deployment stop|start|delete [DEPLOYMENT-ID]`, `beam deployment scale`, `beam logs --deployment-id <id>`.",
      "source": "https://docs.beam.cloud/v2/reference/cli"
    },
    {
      "claim": "`beam deploy --json` returns the invoke URL \u2014 the clean way to wire the Go dispatcher in CI",
      "detail": "The deploy call returns {\"deployment_id\", \"deployment_name\", \"invoke_url\", \"version\", \"warning\", \"rollout_action\"}; with --json it is printed as JSON (plus a \"logs\" array). `beam deployment list` does NOT print URLs.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/mixins.py"
    },
    {
      "claim": "URL shape and versioning: the un-versioned root URL is the stable one and keeps working across redeploys",
      "detail": "Format `https://[APP-NAME]-[APP-ID]-[VERSION].app.beam.cloud`. \"The latest version of your app will always be available at the root URL\" \u2014 e.g. https://multiply-712408b.app.beam.cloud always hits latest, while https://multiply-712408b-v3.app.beam.cloud pins version 3. Redeploying mints version N+1; older versions stay invokable at their -vN URL until you `beam deployment stop/delete` them. Store the root URL (no -vN) in the Go config.",
      "source": "https://docs.beam.cloud/v2/endpoint/versioning"
    },
    {
      "claim": "Invoking a deployed task queue over HTTP \u2014 the repo's shape is correct",
      "detail": "POST to the deployment URL (or the stub-id host, e.g. https://<stub-id>.app.beam.cloud), headers `Authorization: Bearer <token>` and `Content-Type: application/json`, body = a flat JSON object of the handler's keyword arguments. Server-side: SerializeHttpPayload decodes the body into map[string]interface{}; if it contains an \"args\" list that becomes positional args, if it contains a \"kwargs\" object that becomes kwargs, OTHERWISE the whole remaining object is used as kwargs. Query-string params are merged into kwargs too (numeric-looking values coerced to float64). Response: HTTP 200 `{\"task_id\": \"<uuid>\"}` \u2014 the key is `task_id`; `id` only appears in the /v2/task status response, so the Go fallback never fires.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/task/serialize.go"
    },
    {
      "claim": "The invoke routes, including an undocumented-per-deployment warmup and a 429",
      "detail": "POST /taskqueue/id/:stubId, /taskqueue/:deploymentName, /taskqueue/:deploymentName/latest, /taskqueue/:deploymentName/v:version, /taskqueue/public/:stubId, plus a /warmup variant of each. Handler returns 400 {\"error\"} on an undecodable body, 429 Too Many Requests when the queue is at max_pending_tasks, 500 otherwise, 200 {\"task_id\"} on success.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/abstractions/taskqueue/http.go"
    },
    {
      "claim": "Pre-warming a GPU container is a documented one-liner",
      "detail": "`curl -X POST 'https://<name>-<id>-v1.app.beam.cloud/warmup' -H 'Authorization: Bearer [TOKEN]'` \u2014 append /warmup to any deployment URL form (id/:stubId/warmup, /:deploymentName/warmup, /:deploymentName/latest/warmup, /:deploymentName/v:version/warmup).",
      "source": "https://docs.beam.cloud/v2/endpoint/keep-warm"
    },
    {
      "claim": "Reading a task's outcome / cancelling",
      "detail": "GET https://api.beam.cloud/v2/task/{TASK_ID}/ with `Authorization: Bearer [TOKEN]`. Returns id, status, created_at/started_at/ended_at, container_id, outputs[] (name/url/expires_in, default 3600s), stats.active_containers, stats.queue_depth, and the full stub.config. Statuses: PENDING, RUNNING, COMPLETE, RETRY, CANCELLED, TIMEOUT, EXPIRED, FAILED. Cancel: DELETE https://api.beam.cloud/v2/task/cancel/ with body {\"task_ids\":[\u2026]}.",
      "source": "https://docs.beam.cloud/v2/task-queue/query-status"
    },
    {
      "claim": "Auth: one workspace token invokes every deployment in the workspace",
      "detail": "Token comes from the dashboard at https://platform.beam.cloud/settings/api-keys and is stored by the CLI in ~/.beam/config.ini. All APIs use bearer auth. The middleware does `strings.TrimPrefix(authHeader, \"Bearer \")` and falls back to a `?auth_token=` query param; the token row is scoped to a workspace (token_type workspace_primary / workspace / workspace_restricted / admin / machine), so a single workspace token authenticates all six deployments. `authorized=False` makes a queue public, at a different URL (https://app.beam.cloud/endpoint/public/[STUB-ID]).",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/auth/http.go"
    },
    {
      "claim": "CI auth + deploy",
      "detail": "`pip3 install beam-client` then `beam configure default --token $BEAM_TOKEN` (form used in the official CI doc) then `beam deploy file.py:function`. The CLI reference and SDK source instead document `beam config create [NAME] --token \u2026` / `beam config select`; only `config` exists as a group in the SDK CLI source. Prefer `beam config create default --token $BEAM_TOKEN`.",
      "source": "https://docs.beam.cloud/v2/topics/ci"
    },
    {
      "claim": "Volumes: create, share, upload",
      "detail": "`Volume(name=\u2026, mount_path=\u2026)`; declaring it on a decorator creates it on deploy, or `beam volume create [NAME]` up front. \"By default, Volumes are shared across all apps in your Beam account\" \u2014 so several deployments mounting the same name get the same bytes. Upload from a laptop or CI: `beam cp ./weights beam://hidevideo-models-cuda/` (directories and files, with documented path semantics); download `beam cp beam://vol/file .`; inspect `beam ls [VOLUME]`, `beam volume list`; delete `beam volume delete`. Also available inside the container at ./{name} and /volumes/{name} in addition to mount_path.",
      "source": "https://docs.beam.cloud/v2/data/volume"
    },
    {
      "claim": "A Beam Volume has NO read-only mode; read_only exists only on CloudBucket and DurableDisk",
      "detail": "Volume.__init__(name, mount_path) \u2014 that is the whole signature. CloudBucketConfig has `read_only: bool = False` (for a mounted S3/R2 bucket) and the newer DurableDisk dataclass has `read_only: bool = False`. So the model-weights volume is read-write to every deployment that mounts it; enforce read-only by convention, or mount R2 via CloudBucket(read_only=True) instead.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/volume.py"
    },
    {
      "claim": "on_start CAN rely on the volume being mounted",
      "detail": "The official cold-start guidance is exactly this pattern: `@endpoint(on_start=download_models, volumes=[Volume(name=\"weights\", mount_path=CACHE_PATH)])` with on_start reading/writing CACHE_PATH. Mounts are established with the container, before lifecycle code runs. Caveat from the same docs: \"It can take up to 60 seconds for any files written to a distributed volume to become available to other containers.\"",
      "source": "https://docs.beam.cloud/v2/topics/cold-start"
    },
    {
      "claim": "Images: python_packages, system packages, base_image, commands \u2014 all present",
      "detail": "Image(python_version=PythonVersion.Python3, python_packages=[] | \"requirements.txt\", commands=[], base_image=None, base_image_creds=None, env_vars=None, image_id=None), plus chainable .add_python_packages(), .add_commands(), .with_envs(), .with_secrets(), .micromamba()/.add_micromamba_packages(), .build_with_gpu(gpu=\"T4\"), .from_registry(), .from_dockerfile(), .from_id(). ffmpeg is the documented example: Image().add_commands([\"apt-get update -y\", \"apt-get install ffmpeg -y\"]). Default base is ubuntu:22.04 with Python 3.10 (the py-sdk page's \"default 3.8\" is stale).",
      "source": "https://docs.beam.cloud/v2/environment/custom-images"
    },
    {
      "claim": "Constructor `commands` run AFTER `python_packages`; only the chained methods preserve order",
      "detail": "SDK docstring: \"If the `python_packages` variable is set, it will always run before `commands`. To control the order of execution, use the `add_commands` and `add_python_packages` methods. These will be executed in the order they are added.\" So a system lib that a wheel needs at build time must go through .add_commands() chained before .add_python_packages().",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/sdk/src/beta9/abstractions/image.py"
    },
    {
      "claim": "RTX4090 is a current, serverless-available GPU string",
      "detail": "Serverless today: T4 (16Gi), A10G (24Gi), RTX4090 (24Gi), RTX5090 (32Gi). H100, H200, A100-80, L40S, A6000 and others are dedicated on-demand only, reserved with `beam machine reserve --gpu <type>`. `beam machine list` prints live serverless availability and on-demand $/hr (doc snapshot shows RTX4090 \u25cf ready, $0.66/hr on-demand). GpuType enum also accepts RTX5090, RTX6000Ada, RTXPro6000, B200, etc. `gpu=[\"T4\",\"A10G\",\"RTX4090\"]` is a priority-ordered fallback list. gpu_count>1 is gated: \"available by request only\" (gpu_count=1 is auto-set whenever gpu is non-empty, so the repo's explicit 1 is a no-op).",
      "source": "https://docs.beam.cloud/v2/environment/gpu"
    },
    {
      "claim": "Serverless price is per-second and additive: GPU + CPU cores + RAM",
      "detail": "RTX 4090 PCIE (24GB) $0.000191667/sec (= $0.69/hr). RTX 5090 $0.000303/sec, H100 PCIE $0.000986/sec, A100-80 SXM4 $0.000625/sec, L40S $0.000486/sec, A6000 $0.000227778/sec, H200 $0.001136/sec, B200 $0.001561/sec. CPU $0.0000125/sec per core (a \"core\" = 2 vCPU equivalent), RAM $0.0000021/sec per GiB. So process_cuda (RTX4090 + cpu=4 + 16Gi) \u2248 $0.000275/sec \u2248 $0.99/hr of container life; process_whisper / media_task_cuda (cpu=2 + 8Gi) \u2248 $0.000234/sec \u2248 $0.84/hr. T4 and A10G are not listed on the pricing page.",
      "source": "https://www.beam.cloud/pricing"
    },
    {
      "claim": "There is no cold-start charge, and scale-to-zero idle costs nothing but storage",
      "detail": "Charged for: on_start execution, your handler, and every keep_warm_seconds second. NOT charged for: \"Waiting for a machine to start\" and \"Pulling your container image\". Volumes are not billed as compute \u2014 free to 1 TB, then $0.021/GB/month; snapshots included. Billing is by the millisecond. Default keep-warm by type: endpoints/ASGI/realtime 180s, task queues 10s, pods 600s.",
      "source": "https://docs.beam.cloud/v2/resources/pricing-and-billing"
    },
    {
      "claim": "Cold-start composition and numbers",
      "detail": "Docs break a cold start into container start (\"typically under 1s\", custom runtime lazy-loading images from a distributed cache), image load (\"varies based on the size of your model and the dependencies you've added\"), and application start (your on_start, including moving weights onto the GPU). Beam's own published figure for itself is \"Cold Start: ~2\u20133 seconds\" (their provider comparison, methodology: 100 requests per provider over several days, workloads incl. Whisper and ffmpeg); the marketing site says \"Sub-second cold starts\". Per-task cold-start profiles are visible in the dashboard task breakdown. checkpoint_enabled=True snapshots memory after on_start and is supported on RTX4090, H100, A10G (snapshot takes up to 3 min to capture, 5 min to distribute; on failure it silently reverts to normal cold boots until you redeploy).",
      "source": "https://docs.beam.cloud/v2/topics/cold-start"
    },
    {
      "claim": "Queue depth limit: max_pending_tasks defaults to 100 and counts tasks IN FLIGHT, not merely waiting",
      "detail": "put() reads `tasksInFlight` and rejects when `tasksInFlight >= MaxPendingTasks`, returning ErrExceededTaskLimit \u2192 HTTP 429. So running tasks consume the same budget as queued ones; six queues each get their own 100.",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/abstractions/taskqueue/taskqueue.go"
    },
    {
      "claim": "A queued task expires after 2 hours by default \u2014 the queue-wait clock, separate from `timeout`",
      "detail": "`DefaultTaskQueueTaskTTL uint32 = 3600 * 2` is applied when task_policy.ttl == 0, and Expires = enqueue-time + TTL. The dispatcher sweeps in-flight tasks and, for any still UNCLAIMED past Expires, cancels it as TaskExpired (status EXPIRED). Raise it with task_policy=TaskPolicy(ttl=\u2026), max 86400s (>0 and <24h). Note the docs state a different number \u2014 \"Tasks automatically timeout after 20 minutes if they haven't started running\".",
      "source": "https://raw.githubusercontent.com/beam-cloud/beta9/main/pkg/task/dispatch.go"
    },
    {
      "claim": "Concurrent-container caps are per plan, and they are small on the free tier",
      "detail": "Developer: 30 CPU containers / 5 GPU containers. Team ($89/mo): 1,000 CPU / 50 GPU. Growth: unlimited CPU / 1,000+ GPU. Exceeding it surfaces as `concurrency_limit_reached` or `cpu quota exceeded`. The open-source gateway also ships stubLimits of cpu 128000 millicores, memory 32768 MiB, maxReplicas 10, maxGpuCount 2 per stub \u2014 i.e. per-deployment max_containers above ~10 and memory above 32Gi may be clamped.",
      "source": "https://docs.beam.cloud/v2/resources/faq"
    },
    {
      "claim": "Payload size: no documented hard cap on the HTTP invoke path; ~20MB is the documented switch-to-bucket threshold",
      "detail": "Docs recommend a mounted bucket over base64 \"if you are sending large payloads (20+ MB)\". The open-source gateway registers no Echo BodyLimit middleware on the invoke route, but the gRPC path used by the SDK's `.put()` is capped by MaxRecvMsgSize/MaxSendMsgSize = 16 MB. This repo's payloads are small JSON, so this is a non-issue either way.",
      "source": "https://docs.beam.cloud/v2/endpoint/sending-file-payloads"
    },
    {
      "claim": "Secrets and env vars must be declared on the decorator or they are absent at runtime",
      "detail": "`beam secret create KEY VALUE` / `secret list|show|modify|delete`, then `@task_queue(secrets=[\"R2_ACCESS_KEY_ID\", \u2026])` to inject them as environment variables; `env={\"K\":\"V\"}` for non-secret values. Secrets declared on the decorator are also visible to on_start. Explicitly: build-time `.with_envs()/.with_secrets()` on the Image do NOT carry into the runtime container \u2014 \"Runtime environment variables and secrets must be specified in the function decorator directly.\"",
      "source": "https://docs.beam.cloud/v2/environment/secrets"
    },
    {
      "claim": "Latest client version and install",
      "detail": "beam-client 0.2.207 on PyPI (requires_python >=3.8,<4.0). Install `uv tool install beam-client` (or `brew tap beam-cloud/beam && brew install beam` for the CLI alone); upgrade `uv tool upgrade beam-client`; `beam --version` to check. Credentials live in ~/.beam/config.ini.",
      "source": "https://docs.beam.cloud/v2/getting-started/installation"
    }
  ],
  "gotchas": [
    "BLOCKER \u2014 every `on_start=_on_start(pool)` in engine/beam_app.py will kill its container. Beam does not pickle or ship the callable; it records `f\"{module}:{func.__name__}\"` and the container does importlib.import_module + getattr. `_on_start(\"cuda\")` returns a closure named `_start`, so the config says `engine.beam_app:_start`, getattr fails, execute_lifecycle_method raises RunnerException, and the container exits before claiming a task. All three closures also share the name `_start`, so a single module-level `_start` could not disambiguate them. Fix: three module-level functions (`def on_start_cpu(): return _prepare(\"cpu\")` etc.) passed by reference. Nothing in the docs mentions this constraint \u2014 it is only visible in the SDK source. Note the same rule applies to `on_deploy`.",
    "BLOCKER \u2014 `retries=3` does NOT retry application exceptions, so two deliberate designs in engine/beam_app.py do not do what their comments say. The runner only asks for a retry when `retry_on_errors(retry_for, e)` is true, and that function is `any(err for err in errors if type(e) is err)` \u2014 an EXACT type match, not isinstance. With `retry_for` unset (as in all six decorators), a raised exception marks the task Error/FAILED and the gateway completes it; only TaskStatusRetry triggers retryTask. So (a) UploadValidationCallback's \"a failed post raises, which makes Beam retry the whole task\" is false \u2014 the upload stays stuck in uploaded_unverified forever, exactly the failure mode the docstring set out to prevent; (b) `_run_job`'s re-raise after `sink.report_failure` is a terminal failure, not a retry. To get retries you must list the exact classes, e.g. retry_for=[urllib.error.HTTPError, urllib.error.URLError, OSError] \u2014 `retry_for=[Exception]` will NOT catch a RuntimeError. `retries` on its own only covers container-level crashes (OOM/SIGKILL, detected via heartbeat loss). The running-tasks doc's claim that \"an application exception\" is retried three times contradicts the shipped code.",
    "BLOCKER \u2014 boto3 is in none of the three images. engine/storage/object_store.py imports boto3 lazily inside _build_client, so `ObjectStore.from_environment()` raises ImportError on first use in every handler (including validate_upload and media_task_cpu, which have no volume/readiness gate to fail first). Add boto3 (pinned) to _CPU_IMAGE, _CUDA_IMAGE and _WHISPER_IMAGE.",
    "BLOCKER \u2014 no `secrets=` or `env=` on any decorator, so every environment variable the workers read is missing. The handlers need R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY (engine/config.py raises ValueError listing whichever are absent), plus os.environ[\"HIDEVIDEO_API_BASE_URL\"] and os.environ[\"HIDEVIDEO_INTERNAL_API_TOKEN\"] (bare KeyError), plus optional HIDEVIDEO_WORKER_ID / HIDEVIDEO_MODEL_RELEASE. Create them with `beam secret create` and list them in secrets=[\u2026] on all six queues (secrets reach on_start too, which _on_start needs for its ObjectStore).",
    "Six task queues means six `beam deploy` invocations, each with its own `--name` \u2014 and `app=\"hidevideo-cpu\"` does not supply that name. `app` only groups resources in the dashboard; the deployment name (and therefore the URL) comes from `--name` or the decorator's `name=`. With neither set, the name falls back to the working-directory name, so three cpu-profile queues deployed from the same repo would collide onto one deployment and overwrite each other. Give each function a distinct `name=` in the decorator (e.g. hidevideo-process-cpu, hidevideo-validate-upload, \u2026) so CI cannot get it wrong, and keep those names stable \u2014 they are baked into the invoke URL.",
    "The GPU max_containers add up to 8 (2 media_task_cuda + 4 process_cuda + 2 process_whisper) but the Developer plan allows 5 concurrent GPU containers; you will hit `concurrency_limit_reached` under load with no signal in the task payload. Either move to the Team plan (50) or size the three GPU autoscalers to sum to \u22645. The three cpu queues sum to 24, inside the 30 CPU-container limit but only just \u2014 a burst that saturates cpu also starves nothing else, since GPU and CPU quotas are separate.",
    "The 2-hour default task TTL will silently expire real work. process_cuda has timeout=1800 and max_containers=4: a 100-task backlog (which is also exactly max_pending_tasks) drains in up to 100\u00d71800/4 \u2248 12.5 h, so anything not started within 2 h is cancelled as EXPIRED, not FAILED. Set task_policy=TaskPolicy(ttl=\u2026) up to the 86400s maximum, and make the Go reconciler treat EXPIRED as a terminal failure it can requeue \u2
```

## The prompt it was given

Verbatim, so this task can be handed to a fresh agent as-is.

````text
You are researching a deployment target so a hand-written deployment guide is accurate rather
than remembered. Assume your own training data may be out of date: VERIFY everything against
current official documentation.

FIRST: call ToolSearch with query "select:WebSearch,WebFetch" to load the web tools, then use
them. Prefer the vendor's own docs over blog posts. If you cannot verify a claim, mark it
unverified rather than filling it in from memory - a confidently wrong CLI flag in a deployment
guide costs someone an afternoon.

For every fact, give the URL you got it from. Today's date is 2026-08-25.

THE SYSTEM BEING DEPLOYED (so your answers are relevant, not generic):
- A Go 1.24 HTTP control plane (single binary, ~13.7k lines, deps: pgx, gorilla/websocket,
  go-qrcode). It serves REST plus Server-Sent Events plus a WebSocket. It needs no durable
  disk - uploads go browser-to-bucket. It must scale to a small number of instances and it holds
  a Postgres advisory lock for a background reconciler, so only one instance should sweep at a
  time. It reads a DATABASE_URL, an S3-compatible bucket's credentials, and a set of
  HIDEVIDEO_* variables including secrets.
- Python/PyTorch GPU workers on Beam (beam.cloud) as @task_queue deployments, six of them
  across three profiles: cpu (no GPU), cuda (RTX 4090), whisper (RTX 4090). They scale to zero,
  bake model weights into a Volume, and are invoked over plain HTTP with a bearer token.
  Cost control is the entire point: GPU-seconds dominate the bill.
- A Next.js 16 static export (output: 'export') deployed as a static site, with a strict CSP
  including build-time SHA-256 hashes of Next's inline bootstrap, served at the ROOT of the site
  while /api and /ws proxy to the Go app on the SAME origin (the session cookie is
  SameSite=Strict, so a second origin would break auth).
- Supabase Postgres and Cloudflare R2, both already in use.


TARGET: Beam (beam.cloud), hosting the GPU workers.

Find out, current as of now:
1. The @task_queue decorator's current parameter list and semantics: cpu, memory, gpu, gpu_count,
   image, volumes, on_start, autoscaler / QueueDepthAutoscaler, keep_warm_seconds, timeout,
   retries, task_policy. Confirm which of those names are current and which have been renamed
   or removed. The code in this repo uses: app, cpu, memory, image, volumes, on_start,
   QueueDepthAutoscaler(max_containers, tasks_per_container, min_containers), keep_warm_seconds,
   timeout, retries. Verify each one.
2. Deploying: the exact CLI commands to deploy a task queue and to list deployments, how a
   deployment gets a stable invoke URL, and how that URL is versioned when you redeploy (does an
   existing URL keep working?).
3. Invoking a DEPLOYED task queue over plain HTTP: the exact request shape - method, path,
   headers, body - and what the response body contains. This repo's Go dispatcher posts JSON of
   the handler's keyword arguments with a bearer token and reads task_id or id from the response.
   Verify that is right.
4. Authentication: what token, where it comes from, and whether one token can invoke several
   deployments.
5. Volumes: how to create one, how to get ~2GB of model weights into it (from CI, and from a
   local machine), whether a Volume can be shared read-only by several deployments, and whether
   on_start can rely on it being mounted.
6. Images: how python_packages works, how to install a system package (this repo needs ffmpeg
   and currently relies on the imageio-ffmpeg wheel instead), and whether there is a
   base_image or commands parameter.
7. GPU availability and pricing: is RTX4090 a current GPU string, what are the alternatives, what
   is the per-second price, is there a cold-start charge, and what does scale-to-zero actually
   cost while idle.
8. Cold starts: current typical numbers, and what makes them worse (image size, volume size).
9. Any limit that would bite: max task duration, max payload size, concurrent container caps,
   queue depth limits.
````
