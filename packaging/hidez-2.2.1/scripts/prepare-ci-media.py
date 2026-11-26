"""Prepare pinned media tools on native build runners."""
import argparse
import hashlib
import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=['darwin-arm64', 'darwin-x64', 'win32-x64'])
    args = parser.parse_args()
    target = args.target
    destination = ROOT / '.build/ci-media' / target
    source = ROOT / 'standalone/release/prepare-media.py'
    spec = importlib.util.spec_from_file_location('hidez_media', source)
    media = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(media)
    if target != 'darwin-x64':
        media.stage('windows-x64' if target == 'win32-x64' else target, destination)
    else:
        # Fixed release, verified against the publisher's SHA-256 sidecars.
        base = 'https://ffmpeg.martin-riedl.de/download/macos/amd64/1789931006_9.0.2/'
        binary_dir = destination / 'bin'
        binary_dir.mkdir(parents=True, exist_ok=True)
        provenance = []
        for name in ('ffmpeg', 'ffprobe'):
            url = base + name + '.zip'
            with urlopen(Request(url + '.sha256', headers={'User-Agent': 'HIDE-Z-build/2.2.1'}), timeout=60) as response:
                sidecar = response.read(4096).decode('ascii')
            match = re.search(r'\b[0-9a-fA-F]{64}\b', sidecar)
            if not match:
                raise ValueError('Publisher checksum is missing: ' + name)
            expected = match.group().lower()
            with tempfile.TemporaryFile() as archive:
                with urlopen(Request(url, headers={'User-Agent': 'HIDE-Z-build/2.2.1'}), timeout=180) as response:
                    import shutil
                    shutil.copyfileobj(response, archive)
                archive.seek(0)
                actual = media.digest(archive)
                if actual != expected:
                    raise ValueError('Publisher archive checksum mismatch: ' + name)
                archive.seek(0)
                with zipfile.ZipFile(archive) as packed:
                    members = [x for x in packed.namelist() if Path(x).name == name]
                    if len(members) != 1:
                        raise ValueError('Ambiguous media binary: ' + name)
                    binary = binary_dir / name
                    binary.write_bytes(packed.read(members[0]))
                    binary.chmod(0o755)
            if binary.read_bytes()[:8] != bytes.fromhex('cffaedfe07000001'):
                raise ValueError('Media binary must be Mach-O x64: ' + name)
            dependencies = subprocess.check_output(['otool', '-L', str(binary)], text=True).splitlines()[1:]
            if any(not line.strip().startswith(('/usr/lib/', '/System/Library/')) for line in dependencies):
                raise ValueError('Media binary depends on a non-system library: ' + name)
            provenance.append({'name': name, 'url': url, 'archiveSha256': expected,
                               'binarySha256': hashlib.sha256(binary.read_bytes()).hexdigest()})
        import json
        (destination / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    import os
    with open(os.environ['GITHUB_ENV'], 'a', encoding='utf-8') as environment:
        environment.write('HIDEZ_FFMPEG_BUILD_CACHE=' + str((destination / 'bin').resolve()) + '\n')
        environment.write('HIDEZ_CI_MEDIA_BIN=' + str((destination / 'bin').resolve()) + '\n')


if __name__ == '__main__':
    main()
