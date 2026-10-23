"""Sequential variation execution after the protected HV2 base is complete."""

import hashlib
from pathlib import Path
import shutil
import zipfile

from backend.core.hv2_signature import SignatureTransform
from backend.core.video_io import get_video_info
from backend.pipeline.hv2_delivery import select_hv2_sample_indices, validate_hv2_delivery
from .ffmpeg_engine import MediaProbe, VariationRenderError, probe_media, render_edit_intermediate
from .hv2_reprotect import reapply_hv2
from .manifest import resolve_manifest
from .static_cover import (
    ensure_disk_capacity,
    estimate_required_bytes,
    plan_static_cover,
)


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _encoder_diagnostics(result) -> dict:
    """Copy encoder evidence only when this stage actually reported it."""
    if not isinstance(result, dict) or result.get("video_encoder") not in {"libx264", "h264_nvenc"}:
        return {}
    return {key: result[key] for key in (
        "video_encoder", "gpu_acceleration_requested", "gpu_acceleration_used", "video_encoder_fallback",
    ) if key in result}


def attach_delivery_status(results: dict) -> dict:
    """Describe delivery truth without deleting otherwise usable artifacts."""
    summary = results.get("variation_summary")
    issues = []
    if isinstance(summary, dict):
        if (
            int(summary.get("failed") or 0) > 0
            or summary.get("state") == "failed"
            or summary.get("bundle_state") == "failed"
            or summary.get("variation_zip_failed") is True
        ):
            issues.append("variation_processing_failed")
        if int(summary.get("validation_failed") or 0) > 0:
            issues.append("variation_effect_not_confirmed")
        if int(summary.get("metadata_failed") or 0) > 0:
            issues.append("variation_metadata_not_applied")

    delivery = results.get("delivery_validation")
    if isinstance(delivery, dict) and (
        delivery.get("effect_survived") is False
        or delivery.get("effect_status") in {"not_retained", "not_detected", "not_measured", "not_available"}
    ):
        issues.append("base_effect_not_confirmed")

    signature = results.get("hv2_robustness")
    if isinstance(signature, dict) and (
        signature.get("payload_exact_match") is False
        or signature.get("crc_valid") is False
    ):
        issues.append("robust_signature_not_confirmed")

    metadata = results.get("metadata")
    if isinstance(metadata, dict) and metadata.get("enabled") is True and metadata.get("success") is False:
        issues.append("metadata_not_applied")

    audio = results.get("audio_perturbation")
    if isinstance(audio, dict) and audio.get("status") in {"not_applied", "failed"}:
        issues.append("audio_perturbation_not_applied")

    issues = list(dict.fromkeys(issues))
    return {
        **results,
        "delivery_status": "partial_success" if issues else "completed",
        "delivery_issues": issues,
    }


def _source_stem(job) -> str:
    value = job.config.get("_source_filename") or job.config.get("source_filename") or job.video_id if hasattr(job, "video_id") else "video"
    stem = Path(str(value)).stem
    safe = "".join(character for character in stem if character.isalnum() or character in "-_ ").strip()
    return safe or "video"


def _variation_filename(job, index: int, output_module: str = "hv2") -> str:
    return f"approved_{_source_stem(job)}-{output_module}-var{index:02d}.mp4"


def validate_variation(source: Path, destination: Path, reprotection: dict, config: dict) -> dict:
    try:
        report = validate_hv2_delivery(
            original_path=str(source),
            output_path=str(destination),
            sample_indices=reprotection.get("sample_indices", []),
            intended_samples=reprotection.get("intended_samples", []),
            affect_bits=config.get("lsb_affect_bits", 1),
        )
    except Exception as exc:
        return {"status": "failed", "admin_diagnostics": {"error": str(exc)}}

    effect = report.get("effect_status")
    status = {
        "verified": "verified",
        "retained": "verified",
        "degraded": "degraded",
        "not_detected": "not_detected",
        "not_retained": "not_detected",
        "not_available": "not_available",
        "not_measured": "not_available",
    }.get(effect, "verified" if report.get("valid") else "not_detected")
    diagnostics = dict(report)
    profile = reprotection.get("signature_profile")
    if profile:
        try:
            info = get_video_info(str(destination))
            indices = select_hv2_sample_indices(info.get("total_frames", 0), 48)
            signature_report = SignatureTransform(profile).evaluate_video(str(destination), indices)
            diagnostics["signature"] = signature_report
            signature_valid = bool(signature_report.get("payload_exact_match"))
            if "crc_valid" in signature_report:
                signature_valid = signature_valid and bool(signature_report["crc_valid"])
            if not signature_valid and status == "verified":
                status = "degraded"
        except Exception as exc:
            diagnostics["signature"] = {"error": str(exc)}
            if status == "verified":
                status = "degraded"
    return {"status": status, "admin_diagnostics": diagnostics}


def _artifact_record(job, artifact_id: str, kind: str, path: Path, filename: str) -> dict:
    return {
        "artifact_id": artifact_id,
        "kind": kind,
        "path": str(path),
        "filename": filename,
        "relative_path": path.relative_to(job.job_dir).as_posix(),
        "byte_size": path.stat().st_size,
        "checksum": _checksum(path),
        "state": "available",
    }


def _build_bundle(job, completed: list, base_path: Path, artifacts: list, output_module: str = "hv2") -> Path:
    final_path = job.job_dir / "variations.zip"
    temp_path = job.job_dir / ".variations.zip.tmp"
    base_name = f"approved_{_source_stem(job)}-{output_module}.mp4"
    try:
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            archive.write(base_path, arcname=base_name)
            for item in completed:
                archive.write(Path(item["_path"]), arcname=item["filename"])
        temp_path.replace(final_path)
    finally:
        temp_path.unlink(missing_ok=True)
    artifacts.append(_artifact_record(
        job, "bundle", "zip", final_path,
        f"approved_{_source_stem(job)}-{output_module}-variations.zip",
    ))
    return final_path


def package_variation_artifacts(job, results: dict, output_module: str = "hv2") -> dict:
    """Measure and bundle only successful outputs after finalization."""
    settled = results.get("variations", [])
    completed = [item for item in settled if item.get("state") == "completed"]
    artifacts = [
        _artifact_record(job, item["artifact_id"], "variation", Path(item["_path"]), item["filename"])
        for item in completed
    ]
    summary = dict(results.get("variation_summary", {}))
    if completed:
        try:
            base_path = Path(results.get("output_video") or job.output_video_path)
            _build_bundle(job, completed, base_path, artifacts, output_module)
            summary["bundle_state"] = "completed"
        except Exception as exc:
            summary.update(
                bundle_state="failed", variation_zip_failed=True,
                admin_diagnostics={"zip_error": str(exc)},
            )
    for item in settled:
        item.pop("_path", None)
    return {**results, "variation_summary": summary, "_artifact_records": artifacts}


def run_hv2_variations(
    job, base_results: dict, progress, *, output_module: str = "hv2", defer_packaging: bool = False,
    prepare_intermediate=None,
) -> dict:
    mode = job.config.get("hv2_variation_mode", "none")
    if mode == "none":
        return base_results

    manifest = resolve_manifest(
        mode=mode,
        template_ids=job.config.get("hv2_variation_template_ids", []),
        count=job.config.get("hv2_variation_count", 0),
        root_seed=job.config.get("_hv2_variation_seed", 0),
    )
    base_path = Path(base_results.get("output_video") or job.output_video_path)
    has_static_cover = any(item["template_id"] == "capa_estatica" for item in manifest)
    if has_static_cover:
        probe = probe_media(base_path)
    else:
        probe = MediaProbe(0, 0, 0.0, 1.0, False)
    capacity_plans = []
    for item in manifest:
        capacity_item = dict(item)
        if item["template_id"] == "capa_estatica":
            capacity_item["static_cover_plan"] = plan_static_cover(probe, item["seed"])
        capacity_plans.append(capacity_item)
    ensure_disk_capacity(
        job.job_dir,
        estimate_required_bytes(base_path.stat().st_size, probe, capacity_plans),
    )

    variations_dir = job.job_dir / "variations"
    work_dir = variations_dir / ".work"
    variations_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    settled = []
    completed = []
    variation_progress_end = 90.0 if defer_packaging else 98.0
    step = (variation_progress_end - 60.0) / max(len(manifest), 1)

    for offset, entry in enumerate(manifest):
        item = dict(entry)
        edited = work_dir / f"{item['artifact_id']}-edited.mp4"
        destination = variations_dir / f"{item['artifact_id']}.mp4"
        start = 60.0 + offset * step
        progress(start, f"Editing variation {item['index']}/{len(manifest)}")
        try:
            rendering = render_edit_intermediate(
                item["template_id"], base_path, edited, item["seed"],
                timeout_seconds=int(job.config.get("hv2_variation_timeout_seconds", 7200)),
            )
            if prepare_intermediate is not None:
                prepare_intermediate(edited)
            reprotection = reapply_hv2(
                edited, destination, job.config,
                progress_callback=lambda _pct, _message: None,
            )
            validation = validate_variation(edited, destination, reprotection, job.config)
            filename = _variation_filename(job, item["index"], output_module)
            render_encoder = _encoder_diagnostics(rendering)
            final_encoder = _encoder_diagnostics(reprotection)
            item.update(
                **final_encoder,
                state="completed",
                filename=filename,
                module_execution=reprotection.get("module_execution", {}),
                metadata=reprotection.get("metadata", {"enabled": False}),
                validation={"status": validation["status"]},
                admin_diagnostics={
                    "seed": item["seed"],
                    "validation": validation.get("admin_diagnostics", {}),
                    **({"render": render_encoder} if render_encoder else {}),
                    **({"reprotection": final_encoder} if final_encoder else {}),
                },
                _path=str(destination),
            )
            completed.append(item)
        except VariationRenderError as exc:
            destination.unlink(missing_ok=True)
            item.update(
                state="failed",
                error=exc.code,
                validation={"status": "failed"},
                admin_diagnostics={"seed": item["seed"], "error": exc.admin_detail},
            )
        except Exception as exc:
            destination.unlink(missing_ok=True)
            item.update(
                state="failed",
                error="variation_processing_failed",
                validation={"status": "failed"},
                admin_diagnostics={"seed": item["seed"], "error": str(exc)},
            )
        finally:
            edited.unlink(missing_ok=True)
        settled.append(item)
        progress(start + step, f"Variation {item['index']} {item['state']}")

    shutil.rmtree(work_dir, ignore_errors=True)
    completed_count = len(completed)
    failed_count = len(settled) - completed_count
    verification_ok = {"verified", "degraded"}
    validation_failed = sum(
        item.get("state") == "completed"
        and item.get("validation", {}).get("status") not in verification_ok
        for item in settled
    )
    metadata_failed = sum(
        item.get("state") == "completed"
        and item.get("metadata", {}).get("enabled") is True
        and item.get("metadata", {}).get("success") is False
        for item in settled
    )
    if completed_count == 0:
        state = "failed"
    elif failed_count or validation_failed or metadata_failed:
        state = "partial_success"
    else:
        state = "completed"
    summary = {
        "state": state,
        "requested": len(settled),
        "completed": completed_count,
        "failed": failed_count,
        "validation_failed": validation_failed,
        "metadata_failed": metadata_failed,
    }
    progress(90 if defer_packaging else 100, f"{output_module.upper()} variations complete")
    results = {
        **base_results,
        "variations": settled,
        "variation_summary": summary,
    }
    return results if defer_packaging else package_variation_artifacts(job, results, output_module)
