# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules


project_root = Path(SPECPATH).resolve().parents[1]
ffmpeg = Path(__import__("imageio_ffmpeg").get_ffmpeg_exe())

datas = [
    (str(project_root / "frontend"), "frontend"),
    (str(project_root / "packaging" / "model_manifest.json"), "manifest"),
]
binaries = [(str(ffmpeg), "bin")]
hiddenimports = collect_submodules("uvicorn") + collect_submodules("webview")

for package in ("torch", "torchvision", "ultralytics", "whisper", "clip", "cv2"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [str(project_root / "desktop" / "launcher_first_run.py")],
    pathex=[str(project_root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "IPython", "jupyter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Hide Ads First Run",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    target_arch="arm64",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Hide Ads First Run",
)
app = BUNDLE(
    coll,
    name="Hide Ads First Run.app",
    icon=None,
    bundle_identifier="local.hideads.desktop.firstrun",
    info_plist={
        "CFBundleDisplayName": "Hide Ads First Run",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
    },
)

