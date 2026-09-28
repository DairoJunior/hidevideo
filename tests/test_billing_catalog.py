import unittest


class BillingCatalogTests(unittest.TestCase):
    def test_catalog_defines_approved_monthly_quotas(self):
        from backend.billing.catalog import PLANS

        self.assertEqual(PLANS["essential"].video_limit, 10)
        self.assertEqual(PLANS["essential"].image_limit, 40)
        self.assertEqual(PLANS["professional"].video_limit, 20)
        self.assertEqual(PLANS["professional"].image_limit, 100)
        self.assertIsNone(PLANS["scale"].video_limit)
        self.assertIsNone(PLANS["scale"].image_limit)

    def test_every_plan_exposes_the_same_supported_channels(self):
        from backend.billing.catalog import PLANS

        expected = frozenset({
            "hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
            "hide_video_5", "hide_video_6", "hide_video_7",
            "hide_image_1", "hide_image_2",
            "media_tools",
        })
        for plan in PLANS.values():
            self.assertEqual(plan.features, expected)


if __name__ == "__main__":
    unittest.main()
