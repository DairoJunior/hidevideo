from __future__ import annotations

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

