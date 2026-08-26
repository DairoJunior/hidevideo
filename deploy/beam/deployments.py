"""The six Beam deployments, and the one mapping that exists nowhere else.

`engine/beam_app.py` knows a handler's deployment name. `go/internal/config/
config.go` knows which environment variable a pool's invoke URL is read from.
Nothing joined the two, so wiring the workers to the control plane was six lines
of copying by hand into `fly secrets set` — and a mistake in any of them fails
the same quiet way: jobs of one module sit in `pending` while every other module
works, because the dispatcher simply has no URL for that pool.

This file is that join. `deploy.sh` reads it to know what to deploy and what to
print afterwards, and `tests/test_beam_deploy_config.py` holds it against both
sides: every entry names a queue that exists in the worker with the same `app`
and `name`, and every `HIDEVIDEO_BEAM_URL_*` the Go config reads has exactly one
entry here.

Resource configuration deliberately does not appear here. GPU type, memory,
container ceilings and timeouts live on the decorators in `engine/beam_app.py`,
which is what Beam reads at deploy time; a second copy would be a second thing
to drift, and `tests/test_beam_deployment.py` is what checks those.

Python rather than JSON because comments are the point, and because everything
else about deploying this tier is Python: the Beam CLI is a Python package, so
`python3` is present wherever `beam` is.
"""

# Every field is load-bearing:
#
#   handler   the function in engine/beam_app.py. `beam deploy FILE:FUNCTION`.
#   name      the deployment. Beam builds the invoke URL out of it, so it is
#             not cosmetic and it must not change once the control plane holds
#             a URL containing it. Passed as `--name` as well as declared on the
#             decorator: the flag is what actually names the deployment, and the
#             test pins the two together so they cannot diverge.
#   app       a grouping in the dashboard, nothing more. Three deployments share
#             `hidevideo-cpu`. It separates nothing; `name` does.
#   target    the key the Go dispatcher indexes its URL map by. Not a pool:
#             validation and the two media-task deployments run on the cpu and
#             cuda profiles but are their own deployments, because Beam gives
#             every decorated function its own stub and therefore its own URL.
#   url_env   where that URL is read from, on the Fly app.
DEPLOYMENTS = [
    {
        "handler": "process_cpu",
        "name": "hidevideo-process-cpu",
        "app": "hidevideo-cpu",
        "target": "cpu",
        "url_env": "HIDEVIDEO_BEAM_URL_CPU",
        "does": "the pipeline for the modules that need no GPU",
    },
    {
        "handler": "validate_upload",
        "name": "hidevideo-validate-upload",
        "app": "hidevideo-cpu",
        "target": "validate",
        "url_env": "HIDEVIDEO_BEAM_URL_VALIDATE",
        "does": "the probe every completed upload waits on",
    },
    {
        "handler": "media_task_cpu",
        "name": "hidevideo-media-cpu",
        "app": "hidevideo-cpu",
        "target": "media-cpu",
        "url_env": "HIDEVIDEO_BEAM_URL_MEDIA_CPU",
        "does": "compress and rescale — ffmpeg, no weights",
    },
    {
        "handler": "media_task_cuda",
        "name": "hidevideo-media-cuda",
        "app": "hidevideo-cuda",
        "target": "media-cuda",
        "url_env": "HIDEVIDEO_BEAM_URL_MEDIA_CUDA",
        "does": "the reference-face embedding — a model, so the same gate as the pipeline",
    },
    {
        "handler": "process_cuda",
        "name": "hidevideo-process-cuda",
        "app": "hidevideo-cuda",
        "target": "cuda",
        "url_env": "HIDEVIDEO_BEAM_URL_CUDA",
        "does": "the pipeline for the modules that need the GPU",
    },
    {
        "handler": "process_whisper",
        "name": "hidevideo-process-whisper",
        "app": "hidevideo-whisper",
        "target": "whisper",
        "url_env": "HIDEVIDEO_BEAM_URL_WHISPER",
        "does": "the pipeline for the transcription module",
    },
]

# The module `beam deploy` is pointed at. Relative to the repository root, and
# it has to be: Beam serialises an `on_start=` hook as `<module>:<name>`, where
# the module half is `os.path.relpath(module.__file__, start=os.getcwd())`. Run
# the deploy from anywhere else and the gated containers resolve their hook
# against a module path that does not exist. `deploy.sh` enforces the cwd for
# exactly this reason.
MODULE = "engine/beam_app.py"

# Created once per workspace, before the first deploy. Every queue declares all
# seven, because `secrets=` is the only channel that puts a value into a
# container and `on_start` needs the R2 credentials before any handler runs.
#
# `deploy.sh` checks these exist and refuses to deploy without them. A missing
# secret is not a deploy failure — the deploy succeeds, six images are built,
# and then every task raises on its first line.
WORKSPACE_SECRETS = [
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "HIDEVIDEO_API_BASE_URL",
    "HIDEVIDEO_INTERNAL_API_TOKEN",
    "HIDEVIDEO_MODEL_RELEASE",
]

# Created by the first deploy that declares them, so nothing here creates them.
# They are listed because they are where the weights land and what `beam cp` and
# `beam ls` address — and because a Beam volume is shared across the whole
# workspace, so three names rather than one is what keeps the cpu pool from
# syncing 1.5 GB of CUDA weights it will never load.
VOLUMES = [
    "hidevideo-models-cpu",
    "hidevideo-models-cuda",
    "hidevideo-models-whisper",
]
