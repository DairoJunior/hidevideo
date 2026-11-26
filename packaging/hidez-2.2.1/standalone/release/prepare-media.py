"""Stage only the pinned FFmpeg executables for an offline desktop installation."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parent
MAC_BASE = "https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2/"
WIN_URL = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip"
# archive digest, followed by the exact permitted byte digests after extraction
PACKAGES = {
    "darwin-arm64": [
        (MAC_BASE + "ffmpeg.zip", "c8ed4c4e6978a03c485edbfe4e0a5dc2380f8a30bba5150531b31b094492d924",
         {"ffmpeg": "2e11c6f90993cdb79fff84d3f90044d28316b310e75b3e030cfc9a54f2c9d384"}),
        (MAC_BASE + "ffprobe.zip", "fcbe839537485eaee7a7a8bc5cbc0f90d53617e80943e8a5b2e31cb851197ea6",
         {"ffprobe": "2738aa46a7f9acbc8ab09a6715554c90f7de603171ac403726765685df6a0059"}),
    ],
    "windows-x64": [
        (WIN_URL, "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba",
         {"ffmpeg.exe": "3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec",
          "ffprobe.exe": "f0d36ecbbdd3bcfac3efa078c96c7271c2e68b3810595552ac3b7f17e9a65c52"}),
    ],
}


def digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1 << 20), b""):
        result.update(block)
    return result.hexdigest()


def stage(target, dest):
    resources = dest / "bin"
    resources.mkdir(parents=True)
    cache = os.environ.get("HIDEZ_FFMPEG_BUILD_CACHE")
    local = Path(cache) if cache else ROOT.parent / "media-runtime" / ("windows-x64" if target == "windows-x64" else "bin")
    if target == 'darwin-x64':
        if not cache:
            raise ValueError('Mac Intel: indique HIDEZ_FFMPEG_BUILD_CACHE com ffmpeg e ffprobe x64 verificados.')
        for name in ('ffmpeg', 'ffprobe'):
            source = local / name
            with source.open('rb') as stream:
                header = stream.read(8)
            if header != bytes.fromhex('cffaedfe07000001'):
                raise ValueError('O Mac Intel exige ferramentas Mach-O x64: ' + name)
            shutil.copyfile(source, resources / name)
            (resources / name).chmod(0o755)
        shutil.copyfile(ROOT / 'resources' / 'FFmpeg-LICENSE.txt', dest / 'LICENSE.txt')
        return
    for url, archive_hash, files in PACKAGES[target]:
        if all((local / name).is_file() for name in files):
            for name in files:
                shutil.copyfile(local / name, resources / name)
        else:
            with tempfile.TemporaryFile() as archive:
                with urlopen(Request(url, headers={'User-Agent': 'HIDE-Z-build/2.2.1'}), timeout=120) as response:
                    shutil.copyfileobj(response, archive)
                archive.seek(0)
                if digest(archive) != archive_hash:
                    raise ValueError("Checksum incorreto no arquivo de distribuição.")
                with zipfile.ZipFile(archive) as packed:
                    for name in files:
                        entries = [p for p in packed.namelist() if PurePosixPath(p).name == name]
                        if len(entries) != 1:
                            raise ValueError("Executável ausente ou duplicado: " + name)
                        with packed.open(entries[0]) as src, (resources / name).open("xb") as out:
                            shutil.copyfileobj(src, out)
        for name, checksum in files.items():
            file = resources / name
            with file.open("rb") as src:
                if digest(src) != checksum:
                    raise ValueError("Checksum incorreto em " + name)
            file.chmod(0o755)
    shutil.copyfile(ROOT / "resources" / "FFmpeg-LICENSE.txt", dest / "LICENSE.txt")
    urls = [item[0] for item in PACKAGES[target]]
    (dest / "NOTICE.txt").write_text("FFmpeg and FFprobe 9.0.2. Copyright the FFmpeg developers.\n"
        "https://ffmpeg.org/\nBuild origin:\n" + "\n".join(urls) + "\n", encoding="utf-8")


if __name__ == "__main__":
    stage(sys.argv[1], Path(sys.argv[2]))
