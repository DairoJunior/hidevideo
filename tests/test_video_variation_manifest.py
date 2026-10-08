from backend.video_variations.catalog import CATALOG
from backend.video_variations.manifest import resolve_manifest


def test_catalog_contains_every_profile_once():
    assert len(CATALOG) == 17
    assert len({profile.id for profile in CATALOG}) == 17
    assert {profile.id for profile in CATALOG} >= {"capa_estatica", "blur_entrada"}


def test_manual_manifest_preserves_selection_order_and_var_ids():
    manifest = resolve_manifest("manual", ["gelo", "sutil_clean"], 0, 77)
    assert [(item["artifact_id"], item["template_id"]) for item in manifest] == [
        ("var01", "gelo"), ("var02", "sutil_clean")
    ]


def test_automatic_manifest_is_deterministic_distinct_and_video_seeded():
    first = resolve_manifest("automatic", [], 5, 1001)
    retry = resolve_manifest("automatic", [], 5, 1001)
    second_video = resolve_manifest("automatic", [], 5, 1002)
    assert first == retry
    assert len({item["template_id"] for item in first}) == 5
    assert first != second_video
