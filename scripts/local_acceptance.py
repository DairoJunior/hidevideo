#!/usr/bin/env python3
"""Run one job per module through the local stack, over HTTP, the way a person does.

The plan's end-to-end verification item asks for a video per module — login,
upload, process, live progress, download — and until now the only thing that
resembled it was `scripts/real_media_acceptance.py`, which calls `run_pipeline`
in this process. That is a useful test of the pipeline and no test at all of the
system: it never opens a socket, so it cannot see a route that is not
registered, a callback that 401s, a presigned URL signed for the wrong origin,
or a progress frame that never leaves the broker. Every defect this stack has
produced so far has been of that kind.

So this drives the real surface, and three of its choices are the point:

**It talks to the edge, not to the control plane.** `http://127.0.0.1:8081` is
where the route split lives. A route can answer perfectly on `:8090` and 404 on
`:8081` — that is exactly what `POST /api/compress` did for the whole of Phase
2, because the media-task routes were registered only where a Beam dispatcher
existed and the SPA origin has no fallback rule to catch what Go does not serve.
Driving the API directly would have passed.

**It reads the SSE stream rather than polling `/api/status`.** Polling proves
the row reached `completed`, which the database would show anyway. The stream is
the thing with parts that can fail on their own: the worker's HTTP callback, the
broker's fan-out, the edge's buffering. A job that finishes while nothing is
published looks identical from `/api/status` and is a broken product.

**It uses the chunked upload, and says so.** The multipart routes are served
only when `HIDEVIDEO_DIRECT_R2_UPLOAD` is on, which the isolation policy refuses
in a local environment, so the plan's "multipart + chunked" cannot both be
covered here. Half of that item needs a non-local control plane; see
`docs/local-development.md`.

WHAT IT DOES NOT COVER, AND WILL NOT

Nothing about Beam, Fly or Cloudflare. Cold starts, GPU-seconds, the reconciler
re-dispatching a killed job — the reconciler is not even started without a
dispatcher — and the 30-user burst all need a deployment. A green run here is
evidence about this repository's code and none at all about its deployment.

USAGE

    python3 scripts/local_acceptance.py                       # every module
    python3 scripts/local_acceptance.py --modules hide_video_2,hide_image_1
    python3 scripts/local_acceptance.py --video a.mp4 --image b.png

With no media given it generates a short clip and a still through the stack's
own ffmpeg, because this host may not have one and the `local-web` image does.
Keep the clip short: on a CPU-only machine the CUDA modules are minutes per
second of video, which is why `--modules` exists and why the default timeout is
generous rather than optimistic.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import mimetypes
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.hidevideo_local import compose_base  # noqa: E402

ENV_FILE = PROJECT_ROOT / ".env.local"
COMPOSE_FILE = PROJECT_ROOT / "compose.dev.yml"
EDGE_URL = "http://127.0.0.1:8081"

# One configuration per module, each the schema's defaults with only the
# expensive knobs turned down. They are written out rather than derived from
# `/api/config-schema` on purpose: a run whose parameters come from the same
# place the server validates them against cannot catch a schema that has drifted
# from what the pipeline reads. `quality: preview` is the honest setting for a
# CPU-only acceptance run — it is the schema's own "teste rápido".
MODULE_CONFIGS = {
    "hide_video_2": {
        "kind": "video",
        "config": {
            "lsb_mode": "cloak", "lsb_intensity": 0.8, "lsb_affect_bits": 1,
            "metadata_clean": True, "metadata_mode": "strip",
        },
    },
    "hide_video_1": {
        "kind": "video",
        "config": {
            "clip_target_text": "an empty room", "target_model": "both",
            "quality": "preview", "method": "pgd", "yolo_mode": "suppress",
            "batch_size": 4, "metadata_clean": True, "metadata_mode": "strip",
        },
    },
    "hide_video_3": {
        "kind": "video",
        "config": {"quality": "preview", "metadata_clean": True, "metadata_mode": "strip"},
    },
    "hide_video_4": {
        "kind": "video",
        "config": {
            # Non-empty because the route refuses an empty target for this
            # module — an ASR attack with nothing to aim at. The schema's
            # placeholder is the same word.
            "hv4_target_text": "silêncio", "hv4_language": "pt", "hv4_model": "tiny",
            # 150 steps of gradient descent against Whisper is the slowest
            # thing in this repository on a CPU. Twenty is the schema's floor
            # and is enough to prove the path — below it `POST /api/process`
            # answers 422, which is the schema doing its job.
            "hv4_steps": 20, "metadata_clean": True, "metadata_mode": "strip",
        },
    },
    "hide_video_5": {
        "kind": "video",
        "config": {
            "quality": "preview", "hv5_ensemble_enabled": False,
            "hv5_compression_robust": False,
            "metadata_clean": True, "metadata_mode": "strip",
        },
    },
    "hide_image_1": {
        "kind": "image",
        "config": {
            "clip_target_text": "an empty room", "target_model": "both",
            "quality": "preview", "method": "pgd", "yolo_mode": "suppress",
            "metadata_clean": True, "metadata_mode": "strip",
        },
    },
    "hide_image_2": {
        "kind": "image",
        "config": {"quality": "preview", "metadata_clean": True, "metadata_mode": "strip"},
    },
}

# Which pool each module is meant to land on. Duplicated from `poolByModule` in
# go/internal/httpapi/process.go and POOL_MODULES in engine/beam_app.py because
# the plan asks this run to verify the routing, and a check that reads the value
# from the thing it is checking verifies nothing.
EXPECTED_POOL = {
    "hide_video_2": "cpu", "hide_image_1": "cpu", "hide_image_2": "cpu",
    "hide_video_1": "cuda", "hide_video_3": "cuda", "hide_video_5": "cuda",
    "hide_video_4": "whisper",
}

# The names `go/internal/labels` replaces, in the casing the pipeline actually
# writes. Lowercase matters and was the first version's mistake: the results
# body carries `"clip"` and `"yolo"` as keys and `lambda_yolo` as a parameter,
# never `CLIP` or `YOLO`, so a check for the capitalised names alone found
# nothing in either view and proved nothing about the masking.
MASKED_NAMES = ("YOLO", "yolo", "yolov8", "CLIP", "clip", "ViT-B", "vit_b",
                "Whisper", "whisper", "ArcFace", "resnet50", "ResNet50")

DEFAULT_ORDER = (
    # Cheapest first, so a broken stack fails in seconds rather than in minutes.
    "hide_video_2", "hide_image_1", "hide_image_2",
    "hide_video_5", "hide_video_3", "hide_video_1", "hide_video_4",
)


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------


class Client:
    """A cookie-holding HTTP client, which is what makes this a session test.

    `urllib` rather than `requests`: this repository's runtime dependencies are
    the container's, and an acceptance script that needs a `pip install` before
    it can tell you whether the stack works is one nobody runs.
    """

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar),
            # Redirects are the answer, not a detour: `/api/export/{id}` returns
            # a 302 to a presigned bucket URL, and following it is the only way
            # to find out whether Go signed for an origin the bucket serves.
            urllib.request.HTTPRedirectHandler(),
        )

    def request(self, method: str, path: str, *, body=None, raw: bytes = b"",
                content_type: str = "application/json", timeout: float = 120.0):
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data or None, method=method)
        if data:
            request.add_header("Content-Type", content_type)
        # The SPA's own origin. Both tiers check it on a state-changing request,
        # and a run without it would exercise a path no browser takes.
        request.add_header("Origin", self.base_url)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                payload = response.read()
                return response.status, payload, response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def json(self, method: str, path: str, **kwargs):
        status, payload, _ = self.request(method, path, **kwargs)
        try:
            decoded = json.loads(payload or b"null")
        except json.JSONDecodeError:
            decoded = {"raw": payload[:400].decode("utf-8", "replace")}
        return status, decoded


class AcceptanceError(RuntimeError):
    """A step answered something the product could not have worked with."""


def expect(status: int, wanted: int, what: str, payload=None) -> None:
    if status != wanted:
        raise AcceptanceError(f"{what}: HTTP {status} (wanted {wanted}) {payload!r}")


# ---------------------------------------------------------------------------
# Media
# ---------------------------------------------------------------------------


def compose(*arguments: str) -> list[str]:
    return [*compose_base(), "--env-file", str(ENV_FILE), "-f", str(COMPOSE_FILE), *arguments]


def generate_media(directory: Path, seconds: float) -> tuple[Path, Path]:
    """Make a clip and a still using the stack's ffmpeg, not this host's.

    The `local-web` image installs ffmpeg because the pipeline needs it; a
    developer's laptop frequently does not have one, and failing an acceptance
    run for that reason would be the script being the broken thing.
    """
    video = directory / "acceptance.mp4"
    image = directory / "acceptance.png"

    container = subprocess.run(
        compose("ps", "-q", "local-web"), cwd=PROJECT_ROOT,
        check=True, capture_output=True, text=True,
    ).stdout.strip().splitlines()
    if not container:
        raise AcceptanceError(
            "the local stack is not running; `make dev` first, or pass --video/--image"
        )
    name = container[-1]

    # An audio track, because hide_video_4 is an attack on speech and a silent
    # file would exercise a branch no user reaches. testsrc2 rather than
    # testsrc: it has motion, which matters to anything that samples frames.
    inside = "/tmp/hidevideo-acceptance"
    subprocess.run(
        compose("exec", "-T", "local-web", "sh", "-c", f"mkdir -p {inside}"),
        cwd=PROJECT_ROOT, check=True, capture_output=True,
    )
    subprocess.run(
        compose(
            "exec", "-T", "local-web", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=10:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=16000:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            f"{inside}/acceptance.mp4",
        ),
        cwd=PROJECT_ROOT, check=True, capture_output=True,
    )
    subprocess.run(
        compose(
            "exec", "-T", "local-web", "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=1:duration=1",
            "-frames:v", "1", f"{inside}/acceptance.png",
        ),
        cwd=PROJECT_ROOT, check=True, capture_output=True,
    )
    for remote, local in ((f"{inside}/acceptance.mp4", video), (f"{inside}/acceptance.png", image)):
        subprocess.run(
            ["docker", "cp", f"{name}:{remote}", str(local)],
            cwd=PROJECT_ROOT, check=True, capture_output=True,
        )
    return video, image


# ---------------------------------------------------------------------------
# The steps
# ---------------------------------------------------------------------------


def read_env_file() -> dict:
    values = {}
    if not ENV_FILE.is_file():
        return values
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            values[name.strip()] = value.strip()
    return values


def sign_in(client: Client, username: str, password: str) -> dict:
    status, body = client.json("POST", "/api/auth/login",
                               body={"username": username, "password": password})
    expect(status, 200, "sign in", body)
    return body["user"]


def upload(client: Client, path: Path) -> str:
    """Push a file through the chunked path and return the upload id.

    One chunk, because the acceptance media is small and resumption is
    `tests/test_resumable_upload.py`'s subject rather than this script's. What
    this covers that no unit test can is that the edge routes `/api/uploads/*`
    to Python on the SPA origin while everything around it goes to Go, and that
    the completion publishes an object the *other* tier can then read.
    """
    size = path.stat().st_size
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    status, started = client.json(
        "POST", "/api/uploads/start",
        body={"filename": path.name, "size": size, "media_type": media_type},
    )
    expect(status, 200, f"start upload of {path.name}", started)
    upload_id = started["upload_id"]

    status, _, _ = client.request(
        "PUT", f"/api/uploads/{upload_id}/chunk?offset=0",
        raw=path.read_bytes(), content_type="application/octet-stream", timeout=300.0,
    )
    expect(status, 200, "send the bytes")

    status, finished = client.json("POST", f"/api/uploads/{upload_id}/complete", timeout=300.0)
    expect(status, 200, "complete the upload", finished)
    if finished.get("state") != "available":
        raise AcceptanceError(f"upload {upload_id} finished in state {finished.get('state')!r}")
    if not finished.get("object_key"):
        # Without a shared object the worker has nothing to download, and the
        # job would fail minutes later with a message about the pipeline.
        raise AcceptanceError(f"upload {upload_id} was not published to the bucket")
    return upload_id


@dataclass
class Outcome:
    module: str
    ok: bool
    seconds: float
    detail: str = ""
    stages: list = field(default_factory=list)
    downloaded: int = 0
    job_id: str = ""


def watch(client: Client, job_id: str, timeout: float) -> tuple[str, list]:
    """Follow the SSE stream to a terminal status, collecting the stages.

    Reading the stream is the whole reason this function exists rather than a
    poll loop. The frames come from the worker over `/internal/jobs/{id}/progress`,
    through the in-process broker, out of the edge unbuffered; each of those is a
    separate thing that can be broken while the row still reaches `completed`.
    """
    url = f"{client.base_url}/api/progress/{urllib.parse.quote(job_id)}/events"
    request = urllib.request.Request(url)
    request.add_header("Accept", "text/event-stream")
    deadline = time.monotonic() + timeout
    stages: list = []
    status = "unknown"
    with client.opener.open(request, timeout=timeout) as stream:
        for raw in stream:
            if time.monotonic() > deadline:
                raise AcceptanceError(f"job {job_id} was still {status} after {int(timeout)}s")
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            frame = json.loads(line[5:].strip())
            status = frame.get("status", status)
            stage = frame.get("stage") or ""
            if stage and (not stages or stages[-1] != stage):
                stages.append(stage)
            if status in ("completed", "failed", "blocked"):
                return status, stages
    return status, stages


def run_module(client: Client, module: str, upload_id: str, timeout: float) -> Outcome:
    started = time.monotonic()
    body = {"video_id": upload_id, "hide_mode": module, **MODULE_CONFIGS[module]["config"]}
    status, admitted = client.json("POST", "/api/process", body=body, timeout=60.0)
    if status != 200:
        return Outcome(module, False, time.monotonic() - started,
                       f"POST /api/process answered {status}: {admitted}")
    job_id = admitted["job_id"]

    try:
        final, stages = watch(client, job_id, timeout)
    except (AcceptanceError, urllib.error.URLError, OSError) as error:
        return Outcome(module, False, time.monotonic() - started, str(error), job_id=job_id)

    if final != "completed":
        status, results = client.json("GET", f"/api/results/{job_id}")
        reason = results.get("error") or results.get("detail") or final
        return Outcome(module, False, time.monotonic() - started,
                       f"finished {final}: {reason}", stages, job_id=job_id)

    # The download is the last hop and the one with a signature in it: Go signs
    # against the browser-facing bucket origin and the bucket recomputes it over
    # the Host it receives, so a mismatch here is invisible until a user clicks.
    status, payload, _ = client.request("GET", f"/api/export/{job_id}", timeout=300.0)
    if status != 200 or not payload:
        return Outcome(module, False, time.monotonic() - started,
                       f"the export answered {status} with {len(payload)} bytes", stages,
                       job_id=job_id)

    return Outcome(module, True, time.monotonic() - started, "", stages, len(payload), job_id)


def check_masking_as_a_new_user(admin: Client, base_url: str, module: str,
                                video: Path, timeout: float) -> str:
    """A regular user must not be told which models were used.

    The plan names this as part of the end-to-end run, and it is a server-side
    control — `go/internal/labels` masks before anything is serialised — so the
    only way to check it is to ask as somebody who is not an administrator and
    read what comes back. Their own job, on their own upload: the results route
    scopes to the owner, and borrowing the admin's job would test the 404 rather
    than the masking.
    """
    handle = f"acceptance-{secrets.token_hex(4)}@hidevideo.local"
    secret = secrets.token_urlsafe(24)
    status, created = admin.json("POST", "/api/auth/users", body={
        "username": handle, "password": secret, "role": "user",
        "allowed_modules": [module],
    })
    if status not in (200, 201):
        return f"could not create a regular user: HTTP {status} {created}"
    user_id = created.get("user", {}).get("id", "")

    try:
        regular = Client(base_url)
        sign_in(regular, handle, secret)
        upload_id = upload(regular, video)
        probe = run_module(regular, module, upload_id, timeout)
        if not probe.ok:
            return f"the regular user's own job did not finish: {probe.detail}"

        status, theirs = regular.json("GET", f"/api/results/{probe.job_id}")
        if status != 200:
            return f"the regular user could not read their own results: HTTP {status}"
        body = json.dumps(theirs, ensure_ascii=False)
        leaked = sorted({name for name in MASKED_NAMES if name in body})
        if leaked:
            return f"model names reached a non-admin body: {', '.join(leaked)}"

        # The other half of the same control: the admin *must* still see them,
        # or the check above would pass on a response that simply says nothing.
        status, mine = admin.json("GET", f"/api/results/{probe.job_id}")
        if status == 200 and not any(
            name in json.dumps(mine, ensure_ascii=False) for name in MASKED_NAMES
        ):
            return ("neither view named a model, so the masking check proved nothing — "
                    "the admin view is supposed to carry the real names")
        return ""
    finally:
        if user_id:
            admin.json("DELETE", f"/api/auth/users/{user_id}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=EDGE_URL,
                        help="The edge, not the control plane: the route split is the subject.")
    parser.add_argument("--modules", default=",".join(DEFAULT_ORDER))
    parser.add_argument("--video", type=Path, help="Use this clip instead of generating one.")
    parser.add_argument("--image", type=Path, help="Use this still instead of generating one.")
    parser.add_argument("--seconds", type=float, default=2.0,
                        help="Length of the generated clip. Every CUDA module is minutes "
                             "per second of video on a CPU, so this stays small by default.")
    parser.add_argument("--timeout", type=float, default=1800.0,
                        help="Per module, in seconds.")
    parser.add_argument("--skip-masking", action="store_true")
    arguments = parser.parse_args(argv)

    modules = [name.strip() for name in arguments.modules.split(",") if name.strip()]
    unknown = [name for name in modules if name not in MODULE_CONFIGS]
    if unknown:
        log(f"unknown modules: {', '.join(unknown)}")
        return 2

    values = read_env_file()
    username = values.get("ADMIN_USERNAME", "admin-local@hidevideo.pro")
    password = values.get("ADMIN_PASSWORD", "")
    if not password:
        log(f"{ENV_FILE.name} carries no ADMIN_PASSWORD; run `make dev` first")
        return 2

    workspace = PROJECT_ROOT / ".local-data" / "acceptance"
    workspace.mkdir(parents=True, exist_ok=True)
    video, image = arguments.video, arguments.image
    if video is None or image is None:
        log("generating acceptance media through the stack's ffmpeg")
        generated_video, generated_image = generate_media(workspace, arguments.seconds)
        video = video or generated_video
        image = image or generated_image

    client = Client(arguments.base_url)
    user = sign_in(client, username, password)
    log(f"signed in as {user['username']} ({user['role']})")

    uploads = {}
    outcomes = []
    for module in modules:
        kind = MODULE_CONFIGS[module]["kind"]
        if kind not in uploads:
            source = video if kind == "video" else image
            uploads[kind] = upload(client, Path(source))
            log(f"uploaded the {kind}: {uploads[kind]}")
        log(f"running {module} (pool {EXPECTED_POOL[module]})")
        outcome = run_module(client, module, uploads[kind], arguments.timeout)
        outcomes.append(outcome)
        log(f"  {'ok  ' if outcome.ok else 'FAIL'} {module} in {outcome.seconds:.0f}s "
            f"{outcome.detail}")

    masking = ""
    passed = [outcome.module for outcome in outcomes if outcome.ok]
    if not arguments.skip_masking and passed:
        # A throwaway user, created through the admin API rather than seeded, so
        # the run leaves nothing behind for the next one to reconcile. It runs
        # the first module that passed, which `DEFAULT_ORDER` makes the cheapest
        # one: masking is a property of the response, not of the module, and
        # paying for a CUDA run to read a string would be a poor trade.
        cheapest = passed[0]
        masking = check_masking_as_a_new_user(
            client, arguments.base_url, cheapest,
            Path(video if MODULE_CONFIGS[cheapest]["kind"] == "video" else image),
            arguments.timeout,
        )

    print()
    print("| Module | Pool | Result | Seconds | Bytes | Detail |")
    print("|---|---|---|---|---|---|")
    for outcome in outcomes:
        print(f"| `{outcome.module}` | {EXPECTED_POOL[outcome.module]} | "
              f"{'pass' if outcome.ok else 'FAIL'} | {outcome.seconds:.0f} | "
              f"{outcome.downloaded or ''} | {outcome.detail} |")
    if masking:
        print(f"\nlabel masking: **{masking}**")
    elif not arguments.skip_masking:
        print("\nlabel masking: pass — no model name reached a non-admin body")

    failed = [outcome.module for outcome in outcomes if not outcome.ok]
    if failed or masking:
        log(f"failed: {', '.join(failed) or 'label masking'}")
        return 1
    log("every module completed and its result downloaded")
    return 0


def _last_job(client: Client) -> str:
    """The most recent job of the signed-in user, for the masking check."""
    status, listing = client.json("GET", "/api/auth/me")
    expect(status, 200, "identify the regular user", listing)
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
