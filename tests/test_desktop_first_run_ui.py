import unittest

from desktop.launcher_first_run import LOADING_HTML, friendly_error_html, progress_script


class DesktopFirstRunUiTests(unittest.TestCase):
    def test_loading_copy_does_not_name_internal_models(self):
        self.assertIn("Preparando recursos necessários", LOADING_HTML)
        for internal_name in ("modelo", "whisper", "yolo", "clip"):
            self.assertNotIn(internal_name, LOADING_HTML.lower())

    def test_progress_exposes_only_position_and_total(self):
        script = progress_script(3, 14)
        self.assertIn("Preparando recursos 3 de 14", script)
        self.assertNotIn("whisper", script.lower())
        self.assertNotIn("model", script.lower())

    def test_error_page_does_not_expose_internal_exception(self):
        page = friendly_error_html(RuntimeError("whisper-tiny /Users/private/model.pt"))
        self.assertIn("Não foi possível concluir a preparação", page)
        self.assertNotIn("whisper", page.lower())
        self.assertNotIn("/Users/private", page)


if __name__ == "__main__":
    unittest.main()
