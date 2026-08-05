# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules


project_root = Path(SPECPATH).resolve().parents[1]
offline_root = project_root / "build" / "offline-resources"
ffmpeg = Path(__import__("imageio_ffmpeg").get_ffmpeg_exe())

datas = [
    (str(project_root / "frontend"), "frontend"),
    (str(offline_root / "models"), "models"),
]
binaries = [(str(ffmpeg), "bin")]
hiddenimports = collect_submodules("uvicorn") + collect_submodules("webview")

for package in ("torch", "torchvision", "ultralytics", "whisper", "clip", "cv2"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [str(project_root / "desktop" / "launcher.py")],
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
    name="Hide Ads",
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
    name="Hide Ads",
)
app = BUNDLE(
    coll,
    name="Hide Ads.app",
    icon=None,
    bundle_identifier="local.hideads.desktop",
    info_plist={
        "CFBundleDisplayName": "Hide Ads",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
    },
)
