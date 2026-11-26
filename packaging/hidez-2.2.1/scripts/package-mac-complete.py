"""Assemble and verify a complete macOS disk image using local inputs only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import struct
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def run(*args):
    subprocess.run([str(arg) for arg in args], check=True)


def write_icns(iconset, output):
    # Modern macOS ICNS stores the PNG representations in tagged chunks.
    tags = {(16, 1): b'icp4', (16, 2): b'ic11', (32, 1): b'icp5', (32, 2): b'ic12',
            (128, 1): b'ic07', (128, 2): b'ic13', (256, 1): b'ic08', (256, 2): b'ic14',
            (512, 1): b'ic09', (512, 2): b'ic10'}
    chunks = []
    for (size, factor), tag in tags.items():
        suffix = '@2x' if factor == 2 else ''
        png = (iconset / ('icon_' + str(size) + 'x' + str(size) + suffix + '.png')).read_bytes()
        if png[:8] != bytes.fromhex('89504e470d0a1a0a') or struct.unpack('>II', png[16:24]) != (size * factor, size * factor):
            raise ValueError('Representação do ícone inválida.')
        chunks.append(tag + struct.pack('>I', len(png) + 8) + png)
    payload = b''.join(chunks)
    output.write_bytes(b'icns' + struct.pack('>I', len(payload) + 8) + payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arch', choices=['arm64', 'x64'])
    parser.add_argument('--electron-zip', required=True, type=Path)
    parser.add_argument('--engine-root', type=Path)
    parser.add_argument('--media-bin', type=Path)
    parser.add_argument('--service-origin', default='https://api.hidevideo.pro')
    parser.add_argument('--node', default='node')
    parser.add_argument('--output-dir', type=Path)
    options = parser.parse_args()
    release = ROOT / 'standalone/release'
    engine = options.engine_root or release / 'native-engines' / ('darwin-' + options.arch)
    media = options.media_bin or ROOT / 'standalone/media-runtime/bin'
    output = options.output_dir.resolve() if options.output_dir else ROOT / 'artifacts'
    output.mkdir(parents=True, exist_ok=True)
    installer = output / ('HIDE-Z-2.2.1-completo-macos-' + options.arch + '.dmg')
    if installer.exists():
        raise SystemExit('Já existe um instalador neste destino; preserve-o antes de gerar outra montagem.')
    with tempfile.TemporaryDirectory(prefix='hidez-mac-full-', dir='/tmp') as temporary:
        work = Path(temporary).resolve()
        distribution = work / 'distribution'
        distribution.mkdir()
        print('1/6 Extraindo o Electron oficial do arquivo local…', flush=True)
        run('/usr/bin/ditto', '-x', '-k', options.electron_zip, distribution)
        disk = work / 'disk'
        disk.mkdir()
        app = disk / 'HIDE-Z Preview.app'
        shutil.move(str(distribution / 'Electron.app'), app)
        info = app / 'Contents/Info.plist'
        metadata = plistlib.loads(info.read_bytes())
        old_executable = metadata['CFBundleExecutable']
        (app / 'Contents/MacOS' / old_executable).rename(app / 'Contents/MacOS/HIDE-Z Preview')
        metadata.update(CFBundleIdentifier='app.hidez.preview', CFBundleName='HIDE-Z Preview',
                        CFBundleDisplayName='HIDE-Z Preview', CFBundleExecutable='HIDE-Z Preview',
                        CFBundleShortVersionString='2.2.1', CFBundleVersion='2.2.1', CFBundleIconFile='hidez.icns')
        metadata.pop('CFBundleURLTypes', None)
        info.write_bytes(plistlib.dumps(metadata, fmt=plistlib.FMT_XML))
        for filename in ['LICENSE', 'LICENSES.chromium.html']:
            source = distribution / filename
            if source.is_file():
                shutil.copyfile(source, app / 'Contents/Resources' / ('LICENSE.electron.txt' if filename == 'LICENSE' else filename))
        for required in ['LICENSE.electron.txt', 'LICENSES.chromium.html']:
            if not (app / 'Contents/Resources' / required).is_file():
                raise RuntimeError('Aviso de licença ausente: ' + required)
        stage = work / 'stage'
        stage.mkdir()
        settings = {'arch': options.arch, 'app': str(app), 'engineRoot': str(engine.resolve()),
                    'mediaBin': str(media.resolve()), 'stage': str(stage),
                    'serviceOrigin': options.service_origin, 'evidence': str(work / 'evidence.json')}
        config = work / 'input.json'
        config.write_text(json.dumps(settings))
        print('2/6 Incluindo o editor, o motor Python e os oito modelos…', flush=True)
        run(options.node, release / 'prepare-mac-complete.cjs', config)
        evidence = json.loads((work / 'evidence.json').read_text())
        metadata['ElectronAsarIntegrity'] = {'Resources/app.asar': {'algorithm': 'SHA256', 'hash': evidence['headerHash']}}
        info.write_bytes(plistlib.dumps(metadata, fmt=plistlib.FMT_XML))
        print('3/6 Preparando o ícone…', flush=True)
        iconset = work / 'hidez.iconset'
        iconset.mkdir()
        for size in [16, 32, 128, 256, 512]:
            for factor in [1, 2]:
                suffix = '@2x' if factor == 2 else ''
                run('/usr/bin/sips', '-z', size * factor, size * factor, release / 'resources/icon.png',
                    '--out', iconset / ('icon_' + str(size) + 'x' + str(size) + suffix + '.png'))
        write_icns(iconset, app / 'Contents/Resources/hidez.icns')
        run('/usr/bin/sips', '-g', 'pixelWidth', '-g', 'pixelHeight', app / 'Contents/Resources/hidez.icns')
        print('4/6 Assinando e verificando o aplicativo local…', flush=True)
        run('/usr/bin/codesign', '--force', '--deep', '--sign', '-', '--entitlements',
            release / 'resources/entitlements.mac.plist', '--timestamp=none', app)
        run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
        retained = output / ('HIDE-Z-2.2.1-completo-macos-' + options.arch + '.app')
        if retained.exists():
            raise RuntimeError('Já existe um aplicativo montado neste destino; preserve-o antes de reconstruir.')
        run('/bin/cp', '-cR', app, retained)
        os.symlink('/Applications', disk / 'Applications')
        print('5/6 Criando a imagem de disco…', flush=True)
        try:
            run('/usr/bin/hdiutil', 'create', '-srcfolder', disk, '-volname', 'HIDE-Z Preview',
                '-fs', 'HFS+', '-format', 'UDZO', installer)
        except subprocess.CalledProcessError:
            print('A criação de DMG não foi permitida/concluída. Preservando o aplicativo completo em ZIP…', flush=True)
            installer = installer.with_suffix('.zip')
            # Workspace folders may acquire Finder/iCloud metadata after the copy.
            # Preserve code, permissions and symlinks without resource-fork metadata.
            run('/usr/bin/ditto', '-c', '-k', '--norsrc', '--keepParent', app, installer)
        print('6/6 Conferindo a imagem e o tamanho final…', flush=True)
        if installer.suffix == '.dmg':
            run('/usr/bin/hdiutil', 'verify', installer)
        else:
            with zipfile.ZipFile(installer) as packed:
                if packed.testzip() is not None:
                    raise RuntimeError('O ZIP não passou pela verificação de integridade.')
        if installer.stat().st_size <= 1_000_000_000:
            raise RuntimeError('O instalador completo precisa ter mais de 1 GB.')
        digest = hashlib.sha256()
        with installer.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        checksum = digest.hexdigest()
        installer.with_suffix(installer.suffix + '.sha256').write_text(checksum + '  ' + installer.name + '\n')
        installer.with_suffix(installer.suffix + '.json').write_text(json.dumps({**evidence, 'installer': installer.name,
            'bytes': installer.stat().st_size, 'sha256': checksum, 'signature': 'ad-hoc', 'notarized': False}, indent=2) + '\n')
        print(installer, flush=True)


if __name__ == '__main__':
    main()
