#!/usr/bin/env python3
"""Validate the shipped frontend's module wiring and content-addressed assets."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


MODE_SUFFIX = {
    "hide_video_1": "hv1",
    "hide_video_2": "hv2",
    "hide_video_3": "hv3",
    "hide_video_4": "hv4",
    "hide_video_5": "hv5",
    "hide_video_6": "hv6",
    "hide_video_7": "hv7",
    "hide_image_1": "himg1",
    "hide_image_2": "himg2",
}

HV2_VARIATION_CONTROL_IDS = {
    "hv2-variation-mode-none",
    "hv2-variation-mode-manual",
    "hv2-variation-mode-automatic",
    "hv2-variation-catalog",
    "hv2-variation-count",
}
SUPPLEMENTAL_MODE_SUFFIX = {"media_tools": "media-tools"}


class IndexContractParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: set[str] = set()
        self.modes: list[str] = []
        self.assets: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        element_id = values.get("id")
        if element_id:
            self.ids.add(element_id)
        classes = set(values.get("class", "").split())
        mode = values.get("data-mode")
        if mode and "mode-card" in classes:
            self.modes.append(mode)
        if tag == "script" and values.get("src"):
            self.assets.append(values["src"])
        if tag == "link" and values.get("rel") == "stylesheet" and values.get("href"):
            self.assets.append(values["href"])


def content_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def verify(root: Path) -> list[str]:
    frontend = root / "frontend"
    html_path = frontend / "index.html"
    app_path = frontend / "js/app.js"
    worker_path = frontend / "service-worker.js"
    errors: list[str] = []

    for required in (html_path, app_path, worker_path):
        if not required.is_file():
            errors.append(f"arquivo obrigatório ausente: {required}")
    if errors:
        return errors

    parser = IndexContractParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    app = app_path.read_text(encoding="utf-8")
    worker = worker_path.read_text(encoding="utf-8")

    if len(parser.modes) != len(set(parser.modes)):
        errors.append("modo duplicado no catálogo")
    if set(parser.modes) != set(MODE_SUFFIX):
        missing = sorted(set(MODE_SUFFIX).difference(parser.modes))
        extra = sorted(set(parser.modes).difference(MODE_SUFFIX))
        errors.append(f"catálogo divergente; ausentes={missing}, extras={extra}")

    for mode in parser.modes:
        suffix = MODE_SUFFIX.get(mode)
        if not suffix:
            continue
        config_id = f"config-{suffix}"
        button_id = f"btn-process-{suffix}"
        if config_id not in parser.ids:
            errors.append(f"configuração ausente para {mode}: {config_id}")
        if button_id not in parser.ids:
            errors.append(f"botão de processamento ausente para {mode}: {button_id}")
        if not re.search(rf"startProcessing\(\s*['\"]{re.escape(mode)}['\"]\s*\)", app):
            errors.append(f"handler de processamento ausente para {mode}")

    for control_id in sorted(HV2_VARIATION_CONTROL_IDS.difference(parser.ids)):
        errors.append(f"controle HV2 ausente: {control_id}")

    asset_paths = [urlsplit(asset).path for asset in parser.assets]
    try:
        variations_position = asset_paths.index("/js/hv2-variations.js")
        app_position = asset_paths.index("/js/app.js")
        if variations_position > app_position:
            errors.append("hv2-variations.js deve carregar antes de app.js")
    except ValueError:
        errors.append("hv2-variations.js deve carregar antes de app.js")

    # The file editor is deliberately not a primary mode card. It is a
    # complementary layer mounted in the options stage and therefore has no
    # standalone process button or mode-selector handler.
    for mode, suffix in SUPPLEMENTAL_MODE_SUFFIX.items():
        if f"config-{suffix}" not in parser.ids:
            errors.append(f"bloco complementar ausente para {mode}: config-{suffix}")
    for mode, suffix in SUPPLEMENTAL_MODE_SUFFIX.items():
        if f"config-{suffix}" not in parser.ids:
            errors.append(f"bloco complementar ausente para {mode}: config-{suffix}")

    for asset_url in parser.assets:
        parsed = urlsplit(asset_url)
        versions = parse_qs(parsed.query).get("v", [])
        relative = parsed.path.lstrip("/")
        asset_path = frontend / relative
        if not asset_path.is_file():
            errors.append(f"asset ausente: {parsed.path}")
            continue
        expected = content_hash(asset_path)
        if versions != [expected]:
            actual = versions[0] if versions else "ausente"
            errors.append(
                f"hash de asset inválido para {parsed.path}: declarado={actual}, esperado={expected}"
            )
        if asset_url not in worker:
            errors.append(f"asset do HTML ausente no service worker: {asset_url}")

    worker_assets = set(re.findall(r"['\"](/(?:css|js)/[^'\"]+\?v=[a-f0-9]{12})['\"]", worker))
    orphaned = sorted(worker_assets.difference(parser.assets))
    if orphaned:
        errors.append(f"assets órfãos no service worker: {orphaned}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    errors = verify(args.root.resolve())
    if errors:
        for error in errors:
            print(f"ERRO: {error}", file=sys.stderr)
        return 1
    connected_modules = len(MODE_SUFFIX) + len(SUPPLEMENTAL_MODE_SUFFIX)
    print(f"Frontend íntegro: {connected_modules} módulos conectados e assets versionados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
