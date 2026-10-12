import pytest
from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config


def test_hv7_accepts_audio_contract_and_rejects_visual_fields():
    valid = ProcessRequest(
        video_id="audio-1",
        hide_mode="hide_video_7",
        hv7_audio_profile="balanced",
    )
    config = build_job_config(valid)
    assert config["hide_mode"] == "hide_video_7"
    assert config["hv7_audio_profile"] == "balanced"
    assert not any("visual" in key for key in config)

    with pytest.raises(ValidationError):
        ProcessRequest.model_validate({
            "video_id": "audio-1",
            "hide_mode": "hide_video_7",
            "hv7_audio_profile": "balanced",
            "hv6_visual_enabled": True,
        })


@pytest.mark.parametrize("layout", ["dual_track", "stereo_split", "discrete_4ch"])
def test_hv7_accepts_closed_ab_layouts(layout):
    request = ProcessRequest(
        video_id="audio-1",
        hide_mode="hide_video_7",
        hv7_ab_enabled=True,
        hv7_ab_layout=layout,
    )
    assert build_job_config(request)["hv7_ab_layout"] == layout


def test_hv7_rejects_unknown_ab_layout():
    with pytest.raises(ValidationError):
        ProcessRequest(
            video_id="audio-1",
            hide_mode="hide_video_7",
            hv7_ab_layout="hidden_listener",
        )
