from backend.video_variations.pipeline import attach_delivery_status


def test_delivery_status_is_partial_when_any_variation_or_bundle_failed():
    cases = [
        {"variation_summary": {"failed": 1, "state": "partial_success"}},
        {"variation_summary": {"failed": 2, "state": "failed"}},
        {"variation_summary": {"failed": 0, "state": "completed", "bundle_state": "failed"}},
        {"variation_summary": {"failed": 0, "state": "completed", "variation_zip_failed": True}},
    ]
    for result in cases:
        assert attach_delivery_status(result)["delivery_status"] == "partial_success"


def test_delivery_status_is_completed_for_valid_base_without_delivery_failures():
    assert attach_delivery_status({})["delivery_status"] == "completed"
    assert attach_delivery_status({
        "variation_summary": {
            "failed": 0, "state": "completed", "bundle_state": "completed",
        },
    })["delivery_status"] == "completed"


def test_delivery_status_is_partial_when_a_requested_effect_is_not_confirmed():
    cases = [
        ({"delivery_validation": {"effect_status": "not_retained", "effect_survived": False}},
         "base_effect_not_confirmed"),
        ({"hv2_robustness": {"payload_exact_match": False, "crc_valid": False}},
         "robust_signature_not_confirmed"),
        ({"metadata": {"enabled": True, "success": False}},
         "metadata_not_applied"),
        ({"audio_perturbation": {"status": "not_applied", "reason": "no_audio_stream"}},
         "audio_perturbation_not_applied"),
        ({"variation_summary": {"failed": 0, "validation_failed": 1, "state": "partial_success"}},
         "variation_effect_not_confirmed"),
    ]
    for result, issue in cases:
        delivered = attach_delivery_status(result)
        assert delivered["delivery_status"] == "partial_success"
        assert issue in delivered["delivery_issues"]


def test_delivery_status_keeps_degraded_but_surviving_effect_complete():
    delivered = attach_delivery_status({
        "delivery_validation": {"effect_status": "degraded", "effect_survived": True},
        "metadata": {"enabled": True, "success": True},
        "audio_perturbation": {"status": "applied"},
        "hv2_robustness": {"payload_exact_match": True, "crc_valid": True},
    })

    assert delivered["delivery_status"] == "completed"
    assert delivered["delivery_issues"] == []


def test_validation_only_failure_is_not_mislabeled_as_processing_failure():
    delivered = attach_delivery_status({
        "variation_summary": {
            "failed": 0,
            "validation_failed": 1,
            "state": "partial_success",
            "bundle_state": "completed",
        },
    })

    assert delivered["delivery_status"] == "partial_success"
    assert delivered["delivery_issues"] == ["variation_effect_not_confirmed"]


def test_variation_metadata_failure_is_not_mislabeled_as_effect_failure():
    delivered = attach_delivery_status({
        "variation_summary": {
            "failed": 0,
            "validation_failed": 0,
            "metadata_failed": 1,
            "state": "partial_success",
        },
    })

    assert delivered["delivery_status"] == "partial_success"
    assert delivered["delivery_issues"] == ["variation_metadata_not_applied"]
