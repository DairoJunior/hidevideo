from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OPERATIONAL_FILES = (
    ROOT / "frontend" / "index.html",
    ROOT / "frontend" / "js" / "app.js",
    ROOT / "frontend" / "js" / "metadata-controls.js",
    ROOT / "backend" / "core" / "metadata_cleaner.py",
)
PROHIBITED = (
    "meta ads",
    "tiktok ads",
    "google ads",
    "engana a plataforma",
    "aprovado na plataforma",
)


def test_operational_surfaces_do_not_claim_platform_evasion_or_approval():
    findings = []
    for path in OPERATIONAL_FILES:
        text = path.read_text(encoding="utf-8").lower()
        for phrase in PROHIBITED:
            if phrase in text:
                findings.append(f"{path.relative_to(ROOT)}: {phrase}")
    assert findings == []
