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
