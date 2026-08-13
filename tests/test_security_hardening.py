import unittest
from pathlib import Path


class SecurityHardeningTests(unittest.TestCase):
    def test_totp_qr_never_leaves_the_application(self):
        frontend = Path("frontend/admin.html").read_text(encoding="utf-8")
        main = Path("backend/main.py").read_text(encoding="utf-8")
        self.assertNotIn("api.qrserver.com", frontend)
        self.assertNotIn("api.qrserver.com", main)
        self.assertIn("qr_data_uri", frontend)

    def test_production_host_allowlist_is_configurable(self):
        main = Path("backend/main.py").read_text(encoding="utf-8")
        self.assertIn("TrustedHostMiddleware", main)
        self.assertIn("ADVERSARIAL_VIDEO_ALLOWED_HOSTS", main)


if __name__ == "__main__":
    unittest.main()
