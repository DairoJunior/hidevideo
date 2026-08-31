from unittest.mock import patch

from backend.core.metadata_cleaner import process_metadata


class Completed:
    returncode = 0
    stderr = ""


def test_strip_fails_closed_when_sensitive_metadata_survives():
    with patch("backend.core.metadata_cleaner.subprocess.run", return_value=Completed()), patch(
        "backend.core.metadata_cleaner.get_current_metadata",
        return_value={"format": {"location": "REAL-GPS"}},
    ):
        evidence = process_metadata("source.mp4", "output.mp4", mode="strip")

    assert evidence["success"] is False
    assert evidence["verification"]["metadata_map_removed"] is False
    assert evidence["verification"]["residual_sensitive_fields"] == ["location"]


def test_simulated_iphone_strips_first_writes_coherent_declared_profile_and_verifies():
    commands = []

    def run(command, **_kwargs):
        commands.append(command)
        return Completed()

    written = {
        "format": {
            "make": "Apple",
            "model": "iPhone 17 Pro",
            "software": "26.0",
            "hidevideo_profile_origin": "simulated",
        }
    }
    with patch("backend.core.metadata_cleaner.subprocess.run", side_effect=run), patch(
        "backend.core.metadata_cleaner.get_current_metadata", return_value=written
    ):
        evidence = process_metadata(
            "source.mp4", "output.mp4", mode="simulate_iphone", seed=1
        )

    command = commands[0]
    assert command[command.index("-map_metadata") + 1] == "-1"
    assert "use_metadata_tags" in command
    assert evidence["success"] is True
    assert evidence["verification"]["strip_first"] is True
    assert evidence["verification"]["post_write_verified"] is True
    assert evidence["profile"]["make"] == "Apple"
    assert evidence["profile"]["model"] == "iPhone 17 Pro"


def test_simulated_profile_verifies_flat_ffmpeg_fallback_metadata():
    written = {
        "make": "Apple",
        "model": "iPhone 17 Pro",
        "software": "26.0",
        "hidevideo_profile_origin": "simulated",
    }
    with patch("backend.core.metadata_cleaner.subprocess.run", return_value=Completed()), patch(
        "backend.core.metadata_cleaner.get_current_metadata", return_value=written
    ):
        evidence = process_metadata(
            "source.mp4", "output.mp4", mode="simulate_iphone", seed=1
        )

    assert evidence["success"] is True
    assert evidence["verification"]["post_write_verified"] is True
