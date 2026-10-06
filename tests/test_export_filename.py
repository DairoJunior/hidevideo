import unittest


class ExportFilenameTests(unittest.TestCase):
    def test_filename_includes_video_module_before_extension(self):
        from backend.api.routes_export import build_export_filename

        self.assertEqual(
            build_export_filename("MVS_VID_VENDA022", "hide_video_2"),
            "approved_MVS_VID_VENDA022-hv2.mp4",
        )
        self.assertEqual(
            build_export_filename("MVS_VID_VENDA022", "hide_video_2", "720x1280"),
            "approved_MVS_VID_VENDA022-hv2-720x1280.mp4",
        )

    def test_variation_filename_extends_current_hv2_name(self):
        from backend.api.routes_export import build_export_filename

        self.assertEqual(
            build_export_filename("78", "hide_video_2", variation_index=1),
            "approved_78-hv2-var01.mp4",
        )
        self.assertEqual(
            build_export_filename("78", "hide_video_2", "720x1280", variation_index=1),
            "approved_78-hv2-var01-720x1280.mp4",
        )

    def test_hv7_export_names_extend_original_stem(self):
        from backend.api.routes_export import build_export_filename

        self.assertEqual(
            build_export_filename("78", "hide_video_7"),
            "approved_78-hv7.mp4",
        )
        self.assertEqual(
            build_export_filename("78", "hide_video_7", variation_index=1),
            "approved_78-hv7-var01.mp4",
        )


if __name__ == "__main__":
    unittest.main()
