import unittest

from backend.web.cache_policy import cache_control_for_request


class CachePolicyTests(unittest.TestCase):
    def test_versioned_public_asset_is_immutable(self):
        self.assertEqual(
            cache_control_for_request("/js/app.js", "v=0123456789ab", False),
            "public, max-age=31536000, immutable",
        )

    def test_unversioned_asset_must_revalidate(self):
        self.assertEqual(
            cache_control_for_request("/css/styles.css", "", False),
            "no-cache",
        )

    def test_sensitive_and_authenticated_routes_are_never_stored(self):
        paths = (
            "/",
            "/login",
            "/admin",
            "/api/uploads",
            "/api/multipart/start",
            "/api/desktop/token",
            "/download/result.mp4",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(
                    cache_control_for_request(path, "", True),
                    "private, no-store",
                )

    def test_service_worker_itself_always_revalidates(self):
        self.assertEqual(
            cache_control_for_request("/service-worker.js", "", False),
            "no-cache",
        )


if __name__ == "__main__":
    unittest.main()
