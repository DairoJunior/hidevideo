from pathlib import Path
import unittest


HTML = Path("frontend/index.html").read_text(encoding="utf-8")


class HV5UITests(unittest.TestCase):
    def test_hv5_owns_independent_time_visual_and_audio_controls(self):
        required_ids = (
            "time-estimate-hv5",
            "time-estimate-value-hv5",
            "hv5-visual-noise-toggle",
            "hv5-visual-noise-config",
            "hv5-visual-noise-intensity",
            "hv5-audio-toggle",
            "hv5-audio-config",
            "hv5-audio-intensity",
        )
        hv5_section = HTML.split('<section id="config-hv5"', 1)[1].split(
            "</section>", 1
        )[0]
        for control_id in required_ids:
            self.assertIn(f'id="{control_id}"', hv5_section)
        self.assertNotIn('data-visual-noise-mode="hv5"', hv5_section)
