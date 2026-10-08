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


def test_client_cannot_submit_private_variation_seed():
    with pytest.raises(ValidationError):
        request(_hv2_variation_seed=731)
