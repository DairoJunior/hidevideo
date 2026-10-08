# HV2 Video Variations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add up to five manually selected or automatically chosen video variations to every HV2 upload while creating one protected base and reapplying the selected HV2 layer after every visual edit.

**Architecture:** A reusable `backend/video_variations` package owns the 17-profile catalog, deterministic manifests, FFmpeg editing, HV2 reapplication, and media validation. The existing HV2 pipeline creates one protected base; each variation then runs visual editing followed by the same selected Cloak, Embed, or robust-signature layer before persistence. Frontend state in `hv2-variations.js` drives the existing HV2 panel and is reused unchanged for every item in a batch.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, FFmpeg/ffprobe, SQLAlchemy/Alembic/PostgreSQL, vanilla JavaScript, Node test runner, pytest/unittest.

**Spec:** `docs/superpowers/specs/2026-10-05-hv2-video-variations-design.md`

## Global Constraints

- The feature is part of HV2 and must not create a new module ID, top-level mode card, or primary process button.
- The existing HideVideo visual language is authoritative; do not copy the supplied document's design or “VideoForge” name.
- The full HV2 base pipeline runs exactly once per uploaded video; its selected protection transform is then reapplied after the visual edit of every variation.
- Manual and automatic modes are limited to five distinct variations per video.
- One batch configuration applies to every uploaded video; ten videos with five variations may create fifty variation artifacts.
- All 17 profiles participate equally in manual and automatic selection.
- Capa Estática always chooses 10, 15, or 25 minutes from its persisted seed and exposes no special frontend control.
- Variation files extend the existing name as `approved_<original-stem>-hv2-var01.mp4` through `var05`.
- User-facing responses must not expose raw FFmpeg commands, filesystem paths, seeds, signature parameters, or exceptions.
- The protected base remains downloadable even if every variation fails.
- A variation is not complete until the post-edit HV2 reapplication and final signal measurement finish.
- Reapplication repeats only Cloak/Embed and the selected robust signature; it does not repeat OCR, face, audio perturbation, visual noise, or model/classification work already present in the base. The selected metadata policy is finalized on each delivered variation.
- No new Python runtime dependency is allowed; FFmpeg and the standard library implement media processing and ZIP creation.

## Review Focus

- A maximum batch of 20 uploads with five variations must remain sequential per job and must not launch 100 FFmpeg processes concurrently; Task 5 pins this with ordering and concurrency tests.
- Videos without audio must complete every applicable profile without an invalid audio map; Task 2 tests silent input command construction and real-media decoding.
- Capa Estática at the seeded 25-minute choice must be rejected before processing when disk capacity is insufficient, while preserving the protected base; Task 3 tests the estimate and failure result.
- A failed middle variation must not renumber, delete, or block later successful variations; Task 5 tests the complete manifest and partial-success lifecycle.
- Remote workers must upload every completed artifact, and another user must receive 404 for each individual or ZIP download; Tasks 4 and 6 test multi-artifact publication and ownership.
- Every completed variation must record an edit event before an HV2 reapplication event using the same mode, intensity, affected-bit count, and robust profile as its base; Task 5 pins this order and config reuse.

---

### Task 1: Define the HV2 request contract, catalog, and deterministic manifest

**Files:**
- Create: `backend/video_variations/__init__.py`
- Create: `backend/video_variations/catalog.py`
- Create: `backend/video_variations/manifest.py`
- Modify: `backend/api/routes_process.py`
- Test: `tests/test_hv2_variation_contract.py`
- Test: `tests/test_video_variation_manifest.py`

**Interfaces:**
- Produces: `VariationProfile(id: str, label: str, category: str)`, `CATALOG`, `CATALOG_BY_ID`, and `resolve_manifest(mode: str, template_ids: list[str], count: int, root_seed: int) -> list[dict]`.
- Produces request fields: `hv2_variation_mode: Literal["none", "manual", "automatic"]`, `hv2_variation_template_ids: list[str]`, and `hv2_variation_count: int`.
- Produces internal persisted config field `_hv2_variation_seed: int`, generated server-side with `secrets.randbits(63)` when manual or automatic mode is active; clients cannot submit it.
- Manifest entries have exactly `index`, `artifact_id`, `template_id`, `label`, `seed`, and initial `state`.
- Consumes only Python standard-library `dataclasses`, `random.Random`, and Pydantic validation already installed.

- [ ] **Step 1: Write failing request-validation tests**

```python
# tests/test_hv2_variation_contract.py
import pytest
from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config


def request(**changes):
    values = {"video_id": "upload-1", "hide_mode": "hide_video_2"}
    values.update(changes)
    return ProcessRequest(**values)


def test_hv2_variations_default_to_disabled_without_changing_old_requests():
    parsed = request()
    assert parsed.hv2_variation_mode == "none"
    assert parsed.hv2_variation_template_ids == []
    assert parsed.hv2_variation_count == 0


@pytest.mark.parametrize("count", [1, 5])
def test_automatic_mode_accepts_bounded_count(count):
    parsed = request(hv2_variation_mode="automatic", hv2_variation_count=count)
    assert build_job_config(parsed)["hv2_variation_count"] == count


@pytest.mark.parametrize("count", [0, 6])
def test_automatic_mode_rejects_out_of_range_count(count):
    with pytest.raises(ValidationError):
        request(hv2_variation_mode="automatic", hv2_variation_count=count)


def test_manual_mode_rejects_duplicates_unknown_ids_and_more_than_five():
    invalid = [
        ["sutil_clean", "sutil_clean"],
        ["not-a-profile"],
        ["sutil_clean", "warm_crop", "cool_cinematic", "vibrant_boost", "muted_fade", "zoom_quente"],
    ]
    for template_ids in invalid:
        with pytest.raises(ValidationError):
            request(hv2_variation_mode="manual", hv2_variation_template_ids=template_ids)


def test_variation_fields_are_rejected_outside_hv2():
    with pytest.raises(ValidationError):
        ProcessRequest(
            video_id="upload-1",
            hide_mode="hide_video_1",
            hv2_variation_mode="automatic",
            hv2_variation_count=2,
        )


def test_enabled_variations_receive_a_server_owned_persisted_seed(monkeypatch):
    monkeypatch.setattr("backend.api.routes_process.secrets.randbits", lambda _bits: 731)
    config = build_job_config(request(
        hv2_variation_mode="manual",
        hv2_variation_template_ids=["capa_estatica"],
    ))
    assert config["_hv2_variation_seed"] == 731
```

- [ ] **Step 2: Run the contract test and verify RED**

Run: `pytest -q tests/test_hv2_variation_contract.py`

Expected: FAIL because the three HV2 variation fields and cross-field validator do not exist.

- [ ] **Step 3: Add the catalog and closed Pydantic contract**

Implement these stable catalog IDs in `catalog.py`:

```python
PROFILE_ROWS = (
    ("sutil_clean", "Sutil Clean", "geometria_cor"),
    ("warm_crop", "Warm Crop", "cor_quente"),
    ("cool_cinematic", "Cool Cinematic", "cor_fria"),
    ("vibrant_boost", "Vibrant Boost", "saturacao"),
    ("muted_fade", "Muted Fade", "composicao"),
    ("zoom_quente", "Zoom Quente", "cor_quente"),
    ("cinza_suave", "Cinza Suave", "monocromatico"),
    ("reframe_lateral", "Reframe Lateral", "recomposicao"),
    ("sepia_leve", "Sépia Leve", "tom_sepia"),
    ("neon_pop", "Neon Pop", "alta_vibracao"),
    ("foco_central", "Foco Central", "blur_artistico"),
    ("gelo", "Gelo", "cor_fria"),
    ("dark_moody", "Dark Moody", "dark"),
    ("retro_vhs", "Retrô VHS", "retro"),
    ("limpo_pro", "Limpo Pro", "limpeza"),
    ("capa_estatica", "Capa Estática", "especial"),
    ("blur_entrada", "Blur de Entrada", "especial"),
)
```

Add the public fields to `ProcessRequest`, generate the private seed inside
`build_job_config`, and add a model-level validator that enforces:

```python
if mode == "none":
    require ids == [] and count == 0
elif mode == "manual":
    require 1 <= len(ids) <= 5, unique known IDs, and count == 0
elif mode == "automatic":
    require ids == [] and 1 <= count <= 5
require hide_mode == "hide_video_2" whenever mode != "none"
reject any client payload containing _hv2_variation_seed
```

- [ ] **Step 4: Run the contract test and verify GREEN**

Run: `pytest -q tests/test_hv2_variation_contract.py`

Expected: PASS.

- [ ] **Step 5: Write failing deterministic-manifest tests**

```python
# tests/test_video_variation_manifest.py
from backend.video_variations.catalog import CATALOG
from backend.video_variations.manifest import resolve_manifest


def test_catalog_contains_every_profile_once():
    assert len(CATALOG) == 17
    assert len({profile.id for profile in CATALOG}) == 17
    assert {profile.id for profile in CATALOG} >= {"capa_estatica", "blur_entrada"}


def test_manual_manifest_preserves_selection_order_and_var_ids():
    manifest = resolve_manifest("manual", ["gelo", "sutil_clean"], 0, 77)
    assert [(item["artifact_id"], item["template_id"]) for item in manifest] == [
        ("var01", "gelo"), ("var02", "sutil_clean")
    ]


def test_automatic_manifest_is_deterministic_distinct_and_video_seeded():
    first = resolve_manifest("automatic", [], 5, 1001)
    retry = resolve_manifest("automatic", [], 5, 1001)
    second_video = resolve_manifest("automatic", [], 5, 1002)
    assert first == retry
    assert len({item["template_id"] for item in first}) == 5
    assert first != second_video
```

- [ ] **Step 6: Run the manifest tests and verify RED**

Run: `pytest -q tests/test_video_variation_manifest.py`

Expected: FAIL because `manifest.py` does not exist.

- [ ] **Step 7: Implement deterministic manifest resolution**

Use a local `random.Random(root_seed)`, `sample(CATALOG, k=count)` for automatic mode, ordered lookup for manual mode, and derive each entry seed with `rng.getrandbits(63)`. Never use or mutate module-global random state.

- [ ] **Step 8: Run focused tests and commit**

Run: `pytest -q tests/test_hv2_variation_contract.py tests/test_video_variation_manifest.py`

Expected: PASS.

```bash
git add backend/video_variations backend/api/routes_process.py tests/test_hv2_variation_contract.py tests/test_video_variation_manifest.py
git commit -m "feat: define HV2 video variation contract"
```

### Task 2: Build FFmpeg edit intermediates for profiles 1–15 and 17

**Files:**
- Create: `backend/video_variations/ffmpeg_engine.py`
- Test: `tests/test_video_variation_ffmpeg.py`
- Test: `tests/test_video_variation_media.py`

**Interfaces:**
- Consumes: manifest entries and `backend.core.ffmpeg_path.get_ffmpeg`.
- Produces: `MediaProbe(width, height, fps, duration, has_audio)`, `build_edit_command(profile_id: str, source: Path, destination: Path, probe: MediaProbe, seed: int) -> list[str]`, and `render_edit_intermediate(profile_id: str, source: Path, destination: Path, seed: int, timeout_seconds: int) -> dict`.
- `render_edit_intermediate` returns `output_path`, `byte_size`, `probe`, and an admin-only `command_summary`; it raises `VariationRenderError(code, admin_detail)` with a stable code. The intermediate is never registered as a downloadable artifact.

- [ ] **Step 1: Write failing command-contract tests**

```python
# tests/test_video_variation_ffmpeg.py
from pathlib import Path
import pytest

from backend.video_variations.ffmpeg_engine import MediaProbe, build_edit_command

PROBE_WITH_AUDIO = MediaProbe(1080, 1920, 30.0, 30.0, True)


@pytest.mark.parametrize((profile_id, token), [
    ("sutil_clean", "hflip"),
    ("warm_crop", "colorbalance"),
    ("cool_cinematic", "noise="),
    ("vibrant_boost", "rotate="),
    ("muted_fade", "fade=t=out"),
    ("zoom_quente", "crop="),
    ("cinza_suave", "vignette="),
    ("reframe_lateral", "overlay="),
    ("sepia_leve", "hue=h=10"),
    ("neon_pop", "unsharp="),
    ("foco_central", "gblur="),
    ("gelo", "hue=h=-15"),
    ("dark_moody", "eq=brightness=-0.15"),
    ("retro_vhs", "noise="),
    ("limpo_pro", "hqdn3d="),
    ("blur_entrada", "enable='lte(t,5)'"),
])
def test_each_standard_profile_builds_its_required_filter(profile_id, token):
    command = build_edit_command(profile_id, Path("in.mp4"), Path("out.mp4"), PROBE_WITH_AUDIO, 9)
    assert token in " ".join(command)
    assert command[-1] == "out.mp4"
    assert "libx264" in command and "yuv420p" in command and "+faststart" in command


def test_silent_input_omits_audio_map_and_audio_filter():
    silent = MediaProbe(640, 360, 24.0, 5.0, False)
    command = build_edit_command("sutil_clean", Path("in.mp4"), Path("out.mp4"), silent, 9)
    joined = " ".join(command)
    assert "[0:a]" not in joined
    assert "0:a?" not in joined
    assert "atempo" not in joined
```

- [ ] **Step 2: Run the command tests and verify RED**

Run: `pytest -q tests/test_video_variation_ffmpeg.py`

Expected: FAIL because the engine does not exist.

- [ ] **Step 3: Implement probing, common encoding, and all standard filter graphs**

Use one profile table keyed by the 16 non-static IDs. Each entry owns a video graph and one of three audio policies: `tempo_1_1`, `copy`, or `aac_copy_timeline`. Resolve duration-dependent fade-out as `max(0, probe.duration - 0.5)`. End every graph with an even-dimension normalization. Use `-map [v]` plus a conditional audio map, `-c:v libx264 -preset slow -crf 18 -pix_fmt yuv420p -movflags +faststart -y`.

The graph table must encode the percentages and timing in the spec. Keep complex edge treatments as named graph builders rather than inline string concatenation:

```python
GRAPH_BUILDERS = {
    "sutil_clean": _sutil_clean_graph,
    "warm_crop": _warm_crop_graph,
    "cool_cinematic": _cool_cinematic_graph,
    "vibrant_boost": _vibrant_boost_graph,
    "muted_fade": _muted_fade_graph,
    "zoom_quente": _zoom_quente_graph,
    "cinza_suave": _cinza_suave_graph,
    "reframe_lateral": _reframe_lateral_graph,
    "sepia_leve": _sepia_leve_graph,
    "neon_pop": _neon_pop_graph,
    "foco_central": _foco_central_graph,
    "gelo": _gelo_graph,
    "dark_moody": _dark_moody_graph,
    "retro_vhs": _retro_vhs_graph,
    "limpo_pro": _limpo_pro_graph,
    "blur_entrada": _blur_entrada_graph,
}
```

`render_edit_intermediate` must run with `shell=False`, a bounded timeout derived from duration with a configured ceiling, captured stderr, and no raw command in raised public text. Probe the intermediate and reject missing, zero-byte, undecodable, odd-dimension, or duration-zero media before HV2 reapplication begins.

- [ ] **Step 4: Run the command tests and verify GREEN**

Run: `pytest -q tests/test_video_variation_ffmpeg.py`

Expected: PASS.

- [ ] **Step 5: Write a failing real-media matrix test for audio and silent sources**

Create two two-second fixtures with FFmpeg (`testsrc2`, one with `sine`, one with `-an`), render `sutil_clean`, `warm_crop`, `reframe_lateral`, `foco_central`, and `blur_entrada`, then assert every output decodes with `ffmpeg -v error -i output -f null -`, has even dimensions, and retains audio only when the source had audio.

- [ ] **Step 6: Run the real-media test and verify RED, then fix graph compatibility**

Run: `pytest -q tests/test_video_variation_media.py`

Expected RED: at least one graph fails until stream labels, dimensions, and optional audio handling are complete. Make only the graph/runner fixes required by the failing cases.

- [ ] **Step 7: Run focused tests and commit**

Run: `pytest -q tests/test_video_variation_ffmpeg.py tests/test_video_variation_media.py`

Expected: PASS with no FFmpeg stderr warnings treated as failures.

```bash
git add backend/video_variations/ffmpeg_engine.py tests/test_video_variation_ffmpeg.py tests/test_video_variation_media.py
git commit -m "feat: render standard video edit intermediates"
```

### Task 3: Implement seeded Capa Estática and disk preflight

**Files:**
- Create: `backend/video_variations/static_cover.py`
- Modify: `backend/video_variations/ffmpeg_engine.py`
- Test: `tests/test_video_variation_static_cover.py`

**Interfaces:**
- Produces: `StaticCoverPlan(timestamp: float, crop_x_ratio: float, crop_y_ratio: float, duration_seconds: int)` and `plan_static_cover(probe, seed) -> StaticCoverPlan`.
- Produces: `estimate_required_bytes(source_size: int, probe: MediaProbe, plans: list[dict]) -> int` and `ensure_disk_capacity(job_dir, required_bytes) -> None`.
- `capa_estatica` is dispatched by `render_edit_intermediate` but uses its own frame, segment, and concat helpers.

- [ ] **Step 1: Write failing deterministic and capacity tests**

```python
# tests/test_video_variation_static_cover.py
from unittest.mock import patch
import pytest

from backend.video_variations.ffmpeg_engine import MediaProbe
from backend.video_variations.static_cover import (
    InsufficientVariationDisk,
    ensure_disk_capacity,
    plan_static_cover,
)


def test_static_cover_plan_is_seeded_bounded_and_uses_allowed_duration():
    probe = MediaProbe(1080, 1920, 30.0, 100.0, True)
    plan = plan_static_cover(probe, seed=44)
    assert plan == plan_static_cover(probe, seed=44)
    assert 10.0 <= plan.timestamp <= 90.0
    assert 0 <= plan.crop_x_ratio <= 0.4
    assert 0 <= plan.crop_y_ratio <= 0.4
    assert plan.duration_seconds in {600, 900, 1500}


def test_twenty_five_minute_plan_fails_before_render_when_disk_is_short(tmp_path):
    with patch("shutil.disk_usage", return_value=(10_000, 9_500, 500)):
        with pytest.raises(InsufficientVariationDisk):
            ensure_disk_capacity(tmp_path, required_bytes=501)
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `pytest -q tests/test_video_variation_static_cover.py`

Expected: FAIL because the static-cover module does not exist.

- [ ] **Step 3: Implement the seeded plan and three-stage renderer**

Use `random.Random(seed)` to choose timestamp from `[0.1 * duration, 0.9 * duration]`, crop origin within the 40-percent movement range, and duration via `choice((600, 900, 1500))`. Render into a per-variation temporary directory:

1. extract one JPEG frame at the chosen timestamp;
2. loop the zoomed frame with silence into an H.264/AAC segment matching probed FPS and even source dimensions;
3. normalize the protected base to the same stream parameters and concatenate `[static, base, static]` into one intermediate MP4, which Task 5 passes through HV2 again before delivery.

Delete intermediates in `finally`. Run `ensure_disk_capacity` once after the manifest is resolved and before any variation starts, using source size, requested profiles, selected static durations, and a 25-percent safety margin.

- [ ] **Step 4: Add and pass a short real-media test without producing a 10-minute fixture**

Patch `plan_static_cover` in the test to return `duration_seconds=1`, render a one-second source, assert the result duration is approximately three seconds, video decodes, dimensions match, and an AAC stream is present. The production duration choices must remain `(600, 900, 1500)`.

Run: `pytest -q tests/test_video_variation_static_cover.py`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/video_variations/static_cover.py backend/video_variations/ffmpeg_engine.py tests/test_video_variation_static_cover.py
git commit -m "feat: add seeded static cover variation"
```

### Task 4: Persist multiple job artifacts and publish them from remote workers

**Files:**
- Create: `backend/persistence/migrations/versions/0011_job_artifacts.py`
- Modify: `backend/persistence/models.py`
- Modify: `backend/storage/job_repository.py`
- Modify: `backend/core/job_manager.py`
- Modify: `backend/workers/runner.py`
- Test: `tests/test_job_artifact_migration.py`
- Test: `tests/test_job_artifact_repository.py`
- Test: `tests/test_worker_result_artifacts.py`

**Interfaces:**
- Produces table `hidevideo.job_artifacts` keyed by `(job_id, artifact_id)` with `kind`, `filename`, `relative_path`, `object_key`, `storage_backend`, `byte_size`, `checksum`, `state`, `created_at`, and `expires_at`.
- Produces `JobArtifact` dataclass and repository methods `upsert_artifacts(job_id, artifacts)`, `get_artifact(job_id, artifact_id)`, and `list_artifacts(job_id)`.
- Extends `complete_owned(job_id: str, worker_id: str, *, result_key=None, byte_size=None, checksum=None, payload=None, artifacts: list[dict] | None = None) -> bool` so base completion and artifact metadata commit atomically.
- Worker pipeline result may contain internal key `artifacts`, removed before the public result payload is persisted.

- [ ] **Step 1: Write failing migration and repository tests**

Assert the migration creates a foreign key with `ON DELETE CASCADE`, a unique object key, the composite primary key, the closed state constraint `available|expired|deleted|missing`, and expiry index. Repository tests must prove upsert idempotency and that artifact lookup is scoped by both job and artifact ID.

- [ ] **Step 2: Run and verify RED**

Run: `pytest -q tests/test_job_artifact_migration.py tests/test_job_artifact_repository.py`

Expected: FAIL because revision `0011` and repository methods do not exist.

- [ ] **Step 3: Implement migration, model, dataclass, and repository transaction**

Use a composite primary key instead of a globally guessable artifact row ID. `relative_path` may contain only a normalized path below the job workspace; reject absolute paths and `..`. Do not serialize `object_key`, `relative_path`, or checksum through `/api/results`.

- [ ] **Step 4: Write a failing remote-worker publication test**

```python
from pathlib import Path
from unittest.mock import Mock

from backend.core.job_manager import Job
from backend.workers.runner import WorkerRunner


def test_worker_uploads_base_variations_and_zip_before_atomic_completion(tmp_path):
    job = Job(job_id="00000000-0000-0000-0000-000000000010",
              video_id="00000000-0000-0000-0000-000000000020",
              owner_id="00000000-0000-0000-0000-000000000030",
              config={"hide_mode": "hide_video_2", "schema_version": 1})
    jobs = Mock()
    jobs.claim_next.return_value = job
    jobs.renew_lease.return_value = True
    jobs.complete_owned.return_value = True
    uploads = Mock()
    uploads.get.return_value = {"object_key": "uploads/source.mp4"}
    store = Mock()
    store.download_file.side_effect = lambda _key, path: Path(path).write_bytes(b"source")

    def pipeline(claimed, _source, _workspace):
        claimed.output_video_path.write_bytes(b"base")
        variation = claimed.job_dir / "variations" / "var01.mp4"
        variation.parent.mkdir(parents=True, exist_ok=True)
        variation.write_bytes(b"variation")
        bundle = claimed.job_dir / "variations.zip"
        bundle.write_bytes(b"zip")
        return {
            "output_path": str(claimed.output_video_path),
            "variations": [{"artifact_id": "var01", "state": "completed"}],
            "artifacts": [
                {"artifact_id": "var01", "kind": "variation", "path": str(variation),
                 "filename": "approved_clip-hv2-var01.mp4"},
                {"artifact_id": "bundle", "kind": "zip", "path": str(bundle),
                 "filename": "approved_clip-hv2-variations.zip"},
            ],
        }

    runner = WorkerRunner(worker_id="cpu-1", job_repository=jobs,
        upload_repository=uploads, object_store=store, pipeline=pipeline,
        workspace_root=tmp_path, lease_seconds=60, heartbeat_seconds=60)
    assert runner.run_once() is True
    assert store.put_file.call_count == 3
    completion = jobs.complete_owned.call_args.kwargs
    assert [item["artifact_id"] for item in completion["artifacts"]] == ["var01", "bundle"]
    assert "artifacts" not in completion["payload"]
    assert "output_path" not in completion["payload"]
```

- [ ] **Step 5: Run the worker test and verify RED**

Run: `pytest -q tests/test_worker_result_artifacts.py`

Expected: FAIL because `WorkerRunner` uploads only `output_path`.

- [ ] **Step 6: Extend WorkerRunner to upload all artifacts safely**

Validate every artifact path is a file inside the active workspace, upload it below `results/{owner}/{job}/attempt-{attempt}/artifacts/{artifact_id}{suffix}`, compute SHA-256 and size, and pass sanitized metadata to `complete_owned`. If completion loses the lease, delete every object uploaded during that attempt. Never follow an artifact path outside the workspace.

- [ ] **Step 7: Run focused tests and commit**

Run: `pytest -q tests/test_job_artifact_migration.py tests/test_job_artifact_repository.py tests/test_worker_result_artifacts.py tests/test_worker_leases.py`

Expected: PASS.

```bash
git add backend/persistence/migrations/versions/0011_job_artifacts.py backend/persistence/models.py backend/storage/job_repository.py backend/core/job_manager.py backend/workers/runner.py tests/test_job_artifact_migration.py tests/test_job_artifact_repository.py tests/test_worker_result_artifacts.py
git commit -m "feat: persist multiple processing artifacts"
```

### Task 5: Integrate editing and final HV2 reapplication after both base-protection paths

**Files:**
- Create: `backend/video_variations/pipeline.py`
- Create: `backend/video_variations/hv2_reprotect.py`
- Modify: `backend/pipeline/orchestrator.py`
- Modify: `backend/core/job_manager.py`
- Test: `tests/test_hv2_variation_pipeline.py`
- Test: `tests/test_hv2_variation_reprotect.py`
- Test: `tests/test_hv2_variation_batch_capacity.py`

**Interfaces:**
- Consumes: protected `job.output_video_path`, validated HV2 base results, and the exact persisted HV2 request config.
- Produces: `run_hv2_variations(job, base_results, progress) -> dict`, adding public-safe `variations`, `variation_summary`, and internal `artifacts`.
- Produces: `reapply_hv2(source: Path, destination: Path, config: dict, progress_callback=None) -> dict`, which reuses Cloak/Embed intensity, affected bits, and robust-profile selection from the base job and writes robust signatures last.
- Produces variation files at `job.job_dir / "variations" / "varNN.mp4"` and eagerly builds `job.job_dir / "variations.zip"` from the base plus completed variations so remote workers can publish the bundle before their temporary workspace is removed.
- Orchestrator calls the variation pipeline after the streaming or materialized HV2 path returns and before `mark_completed`.

- [ ] **Step 1: Write failing ordering, base-once, and partial-failure tests**

```python
from pathlib import Path
from types import SimpleNamespace

from backend.pipeline import orchestrator
from backend.video_variations import pipeline as variation_pipeline


def test_hv2_protects_base_once_before_variations(monkeypatch, tmp_path):
    events = []
    job = SimpleNamespace(job_id="job", job_dir=tmp_path,
        output_video_path=tmp_path / "output.mp4",
        config={"hide_mode": "hide_video_2", "quality": "vps_cpu",
                "hv2_variation_mode": "automatic", "hv2_variation_count": 2})

    def protect(**_kwargs):
        events.append("protect")
        job.output_video_path.write_bytes(b"protected")
        return {"hide_mode": "hide_video_2", "output_video": str(job.output_video_path)}

    def vary(_job, base_results, _progress):
        events.extend([
            ("edit", Path(base_results["output_video"]).name),
            ("reprotect", "cloak"),
        ])
        return {**base_results, "variations": []}

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", protect)
    monkeypatch.setattr(orchestrator, "run_hv2_variations", vary)
    orchestrator.run_pipeline(job, str(tmp_path / "source.mp4"), manage_job_lifecycle=False)
    assert events == ["protect", ("edit", "output.mp4"), ("reprotect", "cloak")]


def test_failed_middle_variation_keeps_indices_and_later_success(monkeypatch, tmp_path):
    job = SimpleNamespace(job_id="job", job_dir=tmp_path,
        output_video_path=tmp_path / "output.mp4",
        config={"hv2_variation_mode": "manual",
                "hv2_variation_template_ids": ["gelo", "neon_pop", "limpo_pro"]})
    job.output_video_path.write_bytes(b"protected")
    manifest = [
        {"index": i, "artifact_id": f"var{i:02d}", "template_id": profile,
         "label": profile, "seed": i, "state": "pending"}
        for i, profile in enumerate(("gelo", "neon_pop", "limpo_pro"), 1)
    ]
    monkeypatch.setattr(variation_pipeline, "resolve_manifest", lambda **_values: manifest)

    def render(profile_id, source, destination, seed, timeout_seconds):
        assert source == job.output_video_path
        if profile_id == "neon_pop":
            raise variation_pipeline.VariationRenderError("variation_render_failed", "encoder")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(profile_id.encode())
        return {"output_path": str(destination), "byte_size": destination.stat().st_size}

    monkeypatch.setattr(variation_pipeline, "render_edit_intermediate", render)

    def reprotect(source, destination, config, progress_callback=None):
        destination.write_bytes(source.read_bytes())
        return {"output_path": str(destination), "intended_samples": [], "sample_indices": []}

    monkeypatch.setattr(variation_pipeline, "reapply_hv2", reprotect)
    monkeypatch.setattr(variation_pipeline, "validate_variation", lambda *_args, **_kwargs: {"status": "not_available"})
    result = variation_pipeline.run_hv2_variations(job, {"hide_mode": "hide_video_2"}, lambda *_args: None)
    assert [item["artifact_id"] for item in result["variations"]] == ["var01", "var02", "var03"]
    assert [item["state"] for item in result["variations"]] == ["completed", "failed", "completed"]
    assert result["variation_summary"]["state"] == "partial_success"
    assert job.output_video_path.read_bytes() == b"protected"
    assert (tmp_path / "variations.zip").is_file()
```

- [ ] **Step 2: Run and verify RED**

Run: `pytest -q tests/test_hv2_variation_pipeline.py`

Expected: FAIL because no post-HV2 hook exists.

- [ ] **Step 3: Implement one lifecycle owner around both HV2 paths**

Refactor the streaming branch so `_run_hv2_streaming_pipeline` is called with `manage_job_lifecycle=False` and returns the protected-base results without completing the job. Make the materialized HV2 path do the same at its existing completion point. Pass both through one `_complete_hv2_job` helper that:

```python
results = run_hv2_variations(job, base_results, progress)
if manage_job_lifecycle:
    job_manager.register_artifacts(job.job_id, results.pop("_artifact_records", []))
    job_manager.mark_completed(job.job_id, results)
return results
```

For distributed workers, retain the internal artifact list in the returned worker payload but strip paths/object keys before persistence. For variation mode `none`, return the old result shape and progress behavior unchanged.

For each manifest entry, render the visual edit from `output.mp4` into
`variations/.work/varNN-edited.mp4`, then call `reapply_hv2` to create the
downloadable `variations/varNN.mp4`. Reapplication must construct the same
`LSBAttack` configuration used by the base (`lsb_mode`, `lsb_intensity`, and
`lsb_affect_bits`), compose the robust `SignatureTransform` when
`hv2_robustness != "classic"`, and write that signature after LSB. Do not
re-run OCR, face, audio perturbation, visual noise, or classification. Use the
edited intermediate as the audio/timing source, finalize the selected metadata
policy without another pixel encode, and remove the intermediate in `finally`.

After all manifest entries settle, build `variations.zip` atomically with
`zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED,
allowZip64=True)`. Include the protected base and completed variations using
their canonical export names. Register it as artifact ID `bundle`; if ZIP
creation fails, keep all media artifacts and set `variation_zip_failed` in the
summary.

Map base progress into 0–60 percent when variations are enabled; divide 60–98 evenly across manifest entries; reserve 98–100 for validation and finalization. Keep regular-user stage masking through the existing results/progress boundary.

- [ ] **Step 4: Implement and test the post-edit HV2 reapplication boundary**

Add focused tests for both `lsb_mode="cloak"` and `lsb_mode="embed"` that pass a frame through `reapply_hv2`, assert the selected attack receives the persisted intensity and affected-bit count, and assert robust profiles execute in the order `lsb`, then signature. Assert OCR, face, audio perturbation, visual noise, and classification are not invoked again. Decode the delivered variation, verify the selected metadata policy, and validate the final file against the intended samples returned by reapplication. Normalize evidence into `verified`, `degraded`, `not_detected`, `not_available`, or `failed`. Keep measurements in an `admin_diagnostics` child that the results sanitizer removes for non-admin users in Task 6.

- [ ] **Step 5: Write and pass the maximum-batch scheduling regression**

Model 20 frontend-created jobs, each resolving five variations, and instrument the renderer with an active-call counter. Assert maximum active renders per job is one and each job has five distinct artifacts. Do not run real FFmpeg in this test.

Run: `pytest -q tests/test_hv2_variation_pipeline.py tests/test_hv2_variation_reprotect.py tests/test_hv2_variation_batch_capacity.py tests/test_hv2_streaming_pipeline.py tests/test_hv2_robustness.py`

Expected: PASS; legacy HV2 tests prove `none` mode remains unchanged.

- [ ] **Step 6: Commit**

```bash
git add backend/video_variations/pipeline.py backend/video_variations/hv2_reprotect.py backend/pipeline/orchestrator.py backend/core/job_manager.py tests/test_hv2_variation_pipeline.py tests/test_hv2_variation_reprotect.py tests/test_hv2_variation_batch_capacity.py
git commit -m "feat: reapply HV2 after video variation edits"
```

### Task 6: Add secure variation, ZIP, and result APIs

**Files:**
- Modify: `backend/api/routes_export.py`
- Modify: `backend/api/routes_results.py`
- Modify: `backend/auth/labels.py`
- Modify: `backend/core/job_manager.py`
- Test: `tests/test_hv2_variation_exports.py`
- Test: `tests/test_hv2_variation_results.py`
- Modify: `tests/test_export_filename.py`
- Modify: `tests/test_export_retention.py`

**Interfaces:**
- Produces: `build_export_filename(original_name: str, hide_mode: str, resolution: str | None = None, variation_index: int | None = None) -> str`.
- Produces authenticated routes `GET /api/export/{job_id}/variations/{artifact_id}` and `GET /api/export/{job_id}/variations.zip`.
- Produces internal resolver that restores missing local secondary artifacts from object storage using `job_artifacts` metadata.
- Result API returns user-safe variation fields and removes `seed`, `command_summary`, `admin_diagnostics`, paths, keys, and checksums for non-admins.

- [ ] **Step 1: Write failing naming and ownership tests**

```python
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api import routes_export
from backend.auth.models import User


def test_variation_filename_extends_current_hv2_name():
    assert build_export_filename("78", "hide_video_2", variation_index=1) == \
        "approved_78-hv2-var01.mp4"
    assert build_export_filename("78", "hide_video_2", "720x1280", variation_index=1) == \
        "approved_78-hv2-var01-720x1280.mp4"


def test_foreign_user_cannot_download_variation_or_zip(monkeypatch):
    job = SimpleNamespace(job_id="job-1", owner_id="owner", status=SimpleNamespace(value="completed"))
    monkeypatch.setattr(routes_export.job_manager, "get_job", lambda _job_id: job)
    foreign = User(id="other", username="other@example.com", password_hash="x")
    for call in (
        lambda: routes_export.export_variation("job-1", "var01", user=foreign),
        lambda: routes_export.export_variations_zip("job-1", user=foreign),
    ):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(call())
        assert raised.value.status_code == 404
```

- [ ] **Step 2: Run and verify RED**

Run: `pytest -q tests/test_export_filename.py tests/test_hv2_variation_exports.py`

Expected: FAIL because the filename argument and routes do not exist.

- [ ] **Step 3: Implement artifact resolution and downloads**

Accept only `var01` through `var05` and only completed artifacts present in the persisted manifest. Reuse `_get_completed_job` so ownership is checked before artifact existence. Restore a missing local variation or the `bundle` artifact from its private object key. Serve the eagerly created ZIP without rebuilding or adding local directory names.

- [ ] **Step 4: Write failing role-sanitization and partial-manifest tests**

Assert an admin sees seed/filter/validation diagnostics, while a regular user receives `index`, safe label, state, filename, safe validation status, and safe error only. Assert a failed `var02` remains in position between completed `var01` and `var03` and receives no download URL.

- [ ] **Step 5: Implement explicit variation-result sanitization**

Do not rely only on substring replacement for sensitive keys. Add a structural sanitizer for variation entries in `routes_results.py` or `labels.py`, with an allowlist for regular users and the full sanitized representation for admins. Add stable public messages for `variation_render_failed`, `variation_validation_failed`, `insufficient_variation_disk`, and `variation_zip_failed`.

- [ ] **Step 6: Verify retention covers secondary local and remote artifacts**

Extend `JobManager.delete_job` and cleanup tests so job-directory removal deletes local variants/ZIP and repository cleanup deletes every remote `job_artifacts.object_key` before deleting rows. A normal download must not schedule immediate cleanup.

Run: `pytest -q tests/test_hv2_variation_exports.py tests/test_hv2_variation_results.py tests/test_export_filename.py tests/test_export_retention.py`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/api/routes_export.py backend/api/routes_results.py backend/auth/labels.py backend/core/job_manager.py tests/test_hv2_variation_exports.py tests/test_hv2_variation_results.py tests/test_export_filename.py tests/test_export_retention.py
git commit -m "feat: expose secure HV2 variation downloads"
```

### Task 7: Build the reusable frontend variation state and request serializer

**Files:**
- Create: `frontend/js/hv2-variations.js`
- Modify: `frontend/js/process-request.js`
- Modify: `scripts/frontend_contract_matrix.js`
- Test: `tests/test_hv2_variations_frontend.js`
- Modify: `tests/test_process_request_frontend.js`
- Modify: `tests/test_frontend_backend_contract.py`

**Interfaces:**
- Produces browser/CommonJS module `HV2Variations` with `CATALOG`, `defaultState()`, `selectMode(state, mode)`, `toggleTemplate(state, id)`, `setAutomaticCount(state, count)`, `validate(state)`, and `buildFields(state)`.
- `buildLegacyRequest` includes variation fields only when `hideMode === "hide_video_2"`.
- Frontend catalog IDs and labels exactly match backend `PROFILE_ROWS`.

- [ ] **Step 1: Write failing state-machine tests**

```javascript
const test = require('node:test');
const assert = require('node:assert/strict');
const HV2Variations = require('../frontend/js/hv2-variations.js');

test('manual selection keeps order and refuses a sixth item', () => {
  let state = HV2Variations.selectMode(HV2Variations.defaultState(), 'manual');
  for (const id of HV2Variations.CATALOG.slice(0, 5).map(item => item.id)) {
    state = HV2Variations.toggleTemplate(state, id);
  }
  assert.throws(
    () => HV2Variations.toggleTemplate(state, HV2Variations.CATALOG[5].id),
    /até 5/i,
  );
  assert.deepEqual(HV2Variations.buildFields(state).hv2_variation_template_ids,
    HV2Variations.CATALOG.slice(0, 5).map(item => item.id));
});

test('automatic mode accepts only one through five', () => {
  let state = HV2Variations.selectMode(HV2Variations.defaultState(), 'automatic');
  state = HV2Variations.setAutomaticCount(state, 5);
  assert.equal(HV2Variations.buildFields(state).hv2_variation_count, 5);
  assert.throws(() => HV2Variations.setAutomaticCount(state, 6));
});
```

- [ ] **Step 2: Run and verify RED**

Run: `node --test tests/test_hv2_variations_frontend.js`

Expected: FAIL because the module does not exist.

- [ ] **Step 3: Implement immutable state helpers and exact catalog**

Keep DOM code out of this module so state behavior is unit-testable. `none` serializes `mode=none`, empty IDs, and count zero; `manual` serializes ordered IDs and zero count; `automatic` serializes empty IDs and selected count.

- [ ] **Step 4: Add request-envelope and matrix tests, verify RED, then serialize HV2-only fields**

Extend the existing frontend request tests to prove variation fields survive HV2 requests and are omitted from HV1/HV3–HV7/image/tool requests. Update the contract matrix HV2 payload to automatic count five and let Python validate it.

Run: `node --test tests/test_hv2_variations_frontend.js tests/test_process_request_frontend.js && pytest -q tests/test_frontend_backend_contract.py`

Expected: PASS after the serializer update.

- [ ] **Step 5: Commit**

```bash
git add frontend/js/hv2-variations.js frontend/js/process-request.js scripts/frontend_contract_matrix.js tests/test_hv2_variations_frontend.js tests/test_process_request_frontend.js tests/test_frontend_backend_contract.py
git commit -m "feat: add HV2 variation frontend state"
```

### Task 8: Integrate HV2 controls, progress, results, and batch downloads into the existing UI

**Files:**
- Modify: `frontend/index.html`
- Modify: `frontend/css/styles.css`
- Modify: `frontend/js/app.js`
- Modify: `frontend/js/media-result-report.js`
- Modify: `frontend/service-worker.js`
- Test: `tests/test_hv2_variations_ui.py`
- Test: `tests/test_hv2_variations_ui.js`
- Modify: `tests/test_batch_card_download_frontend.py`
- Modify: `tests/test_media_result_report_frontend.js`
- Modify: `tests/test_hv6_asset_versions.py`

**Interfaces:**
- Consumes: `HV2Variations` state and result manifest from Tasks 6–7.
- Produces: one `Variações do vídeo` subsection inside `#config-hv2`, three mode cards, manual 17-card grid, automatic count dropdown 1–5, inline validation, and no new primary process button.
- Produces variation cards with authenticated individual links and one per-source ZIP link for single and batch results.

- [ ] **Step 1: Write failing markup and accessibility tests**

Assert the HV2 panel contains `hv2-variation-mode-none`, `hv2-variation-mode-manual`, `hv2-variation-mode-automatic`, `hv2-variation-catalog`, `hv2-variation-count`, and one existing `btn-process-hv2`; assert all 17 template IDs appear; assert no duration control exists for Capa Estática; assert the controls remain inside `config-hv2` and therefore inherit HV2 server-side/module visibility.

- [ ] **Step 2: Run and verify RED**

Run: `pytest -q tests/test_hv2_variations_ui.py`

Expected: FAIL because the controls are absent.

- [ ] **Step 3: Add existing-style markup and responsive CSS**

Use buttons with `aria-pressed`, a fieldset/legend for mode choice, checkboxes for manual templates, a live selected-count region, and a labeled native select with values 1–5. Profile cards show role-appropriate names/descriptions through existing `<!--A-->` and `<!--U-->` server-side markers. Capa Estática and Blur de Entrada use the same card component and selection behavior as the other 15.

At narrow widths, collapse the profile grid to one column and allow long names/statuses to wrap. At desktop widths, reuse the established card grid tokens; do not introduce a new palette, font, or page-level layout.

- [ ] **Step 4: Write failing DOM-controller tests**

Use a minimal fake DOM or the repository's established source-contract style to assert:

- switching mode hides/shows the correct controls;
- the sixth manual click is rejected with the selected five unchanged;
- `_syncModeConfig("hide_video_2")` writes the current variation fields;
- `startBatchProcessing` reuses the same immutable config for each video;
- no second process handler/button is introduced.

- [ ] **Step 5: Implement controller wiring in `app.js`**

Initialize one HV2 variation state on DOM ready, render from state after every action, call `HV2Variations.validate` before single or batch processing, merge `buildFields` in `_syncModeConfig`, and keep the configuration stable for the duration of a batch. Update time estimates using `base estimate + variation count × source duration factor`; label the value as an estimate, especially for Capa Estática.

- [ ] **Step 6: Write failing result and batch-link tests**

Assert completed manifests render `approved_78-hv2-var01.mp4`, individual links `/api/export/{job}/variations/var01`, and ZIP `/api/export/{job}/variations.zip`; failed entries render their safe message without a link; batch cards expose base and ZIP actions without replacing their existing base download.

- [ ] **Step 7: Implement result rendering and batch actions**

Keep the existing base comparison/report. Append a variations region only when the result includes a manifest. For batch completion, fetch `/api/results/{jobId}` once, then render compact variation/ZIP actions inside that batch card. Encode job and artifact IDs in URLs. Never build a URL from a filename.

- [ ] **Step 8: Version the new/changed assets and pass frontend tests**

Add `hv2-variations.js` before `app.js` in `index.html` and `PUBLIC_ASSETS`. Update query hashes for `app.js`, `styles.css`, `media-result-report.js`, and the new module in both HTML and service worker. Extend asset-version regression coverage.

Run: `node --test tests/test_hv2_variations_ui.js tests/test_hv2_variations_frontend.js tests/test_media_result_report_frontend.js && pytest -q tests/test_hv2_variations_ui.py tests/test_batch_card_download_frontend.py tests/test_hv6_asset_versions.py tests/test_frontend_boundaries.py`

Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add frontend/index.html frontend/css/styles.css frontend/js/app.js frontend/js/media-result-report.js frontend/service-worker.js tests/test_hv2_variations_ui.py tests/test_hv2_variations_ui.js tests/test_batch_card_download_frontend.py tests/test_media_result_report_frontend.js tests/test_hv6_asset_versions.py
git commit -m "feat: show HV2 video variations in the frontend"
```

### Task 9: Run end-to-end acceptance and release verification

**Files:**
- Create: `tests/test_hv2_variations_acceptance.py`
- Modify: `scripts/verify_frontend_release.py`
- Modify: `README.md`

**Interfaces:**
- Consumes all prior contracts.
- Produces no new runtime interface; this task proves the integrated behavior.

- [ ] **Step 1: Write an end-to-end real-media test**

Create two short videos with FFmpeg (one with audio, one silent). Build two HV2 jobs with `manage_job_lifecycle=False`: one manual (`sutil_clean`, `blur_entrada`) and one automatic count five with a fixed server seed injected through the manifest boundary. Assert:

- each base decodes;
- the full base HV2 pipeline ran once per source;
- every completed variation records visual editing before HV2 reapplication;
- Cloak/Embed parameters and robust-profile selection match the base job;
- requested variation counts and distinct IDs are present;
- every completed variation decodes;
- names are `approved_<stem>-hv2-varNN.mp4` through the export helper;
- protected-signal status is one of the five closed values;
- no output path or raw command appears in the regular-user result representation.

- [ ] **Step 2: Run the acceptance test and fix only integration defects**

Run: `pytest -q tests/test_hv2_variations_acceptance.py`

Expected: PASS.

- [ ] **Step 3: Run focused backend and frontend suites**

Run:

```bash
pytest -q \
  tests/test_hv2_variation_contract.py \
  tests/test_video_variation_manifest.py \
  tests/test_video_variation_ffmpeg.py \
  tests/test_video_variation_media.py \
  tests/test_video_variation_static_cover.py \
  tests/test_job_artifact_migration.py \
  tests/test_job_artifact_repository.py \
  tests/test_worker_result_artifacts.py \
  tests/test_hv2_variation_pipeline.py \
  tests/test_hv2_variation_reprotect.py \
  tests/test_hv2_variation_batch_capacity.py \
  tests/test_hv2_variation_exports.py \
  tests/test_hv2_variation_results.py \
  tests/test_hv2_variations_ui.py \
  tests/test_hv2_variations_acceptance.py
node --test \
  tests/test_hv2_variations_frontend.js \
  tests/test_hv2_variations_ui.js \
  tests/test_process_request_frontend.js \
  tests/test_media_result_report_frontend.js
```

Expected: PASS.

- [ ] **Step 4: Run the full repository verification**

Run:

```bash
pytest -q
node --test tests/*.js
python scripts/verify_frontend_release.py
git diff --check
```

Expected: all commands exit 0. If an unrelated pre-existing failure remains, record its exact test and output in the handoff rather than omitting it.

- [ ] **Step 5: Manually inspect the responsive HV2 flow**

Start the supported local stack, sign in as an HV2-enabled regular user and as an administrator, and verify at desktop and narrow mobile widths:

- the controls appear only inside HV2;
- manual selection stops at five;
- automatic dropdown stops at five;
- ten uploaded videos keep the same selection and individual progress cards;
- regular users do not receive admin diagnostics in HTML or result JSON;
- base, individual variation, and ZIP downloads use the approved names.

- [ ] **Step 6: Commit acceptance coverage and any release-manifest update**

```bash
git add tests/test_hv2_variations_acceptance.py scripts/verify_frontend_release.py README.md
git commit -m "test: verify HV2 video variation workflow"
```
