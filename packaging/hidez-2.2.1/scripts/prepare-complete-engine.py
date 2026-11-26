"""Build the complete image worker on its native operating system and architecture."""
import argparse
import hashlib
import importlib.metadata
import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def sha256(file):
    digest = hashlib.sha256()
    with file.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', choices=['darwin-arm64', 'darwin-x64', 'win32-x64'])
    args = parser.parse_args()
    system = {'Darwin': 'darwin', 'Windows': 'win32'}.get(platform.system())
    machine = {'arm64': 'arm64', 'aarch64': 'arm64', 'AMD64': 'x64', 'x86_64': 'x64'}.get(platform.machine())
    if args.target != f'{system}-{machine}':
        raise SystemExit('Execute este comando com Python nativo de ' + args.target + '. Não renomeie binários de outro sistema.')
    source = ROOT / 'standalone/image-engine/source'
    if not (source / 'worker.py').is_file():
        raise SystemExit('As fontes completas do motor não foram incluídas.')
    inventory = ROOT / 'standalone/image-engine/modelos-desabilitados'
    models = json.loads((inventory / 'manifesto.json').read_text())['models']
    for item in models:
        file = inventory / item['file']
        if file.stat().st_size != item['bytes'] or sha256(file) != item['sha256']:
            raise SystemExit('Modelo ausente ou alterado: ' + item['file'])
    work = ROOT / '.build/image-engine' / args.target
    work.mkdir(parents=True, exist_ok=True)
    destination = ROOT / 'standalone/release/native-engines' / args.target
    if (destination / 'image-engine').exists():
        raise SystemExit('Já existe um motor montado para este destino. Preserve-o e use uma cópia nova do projeto para reconstruir.')
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
               '--name', 'HideZImageEngine', '--distpath', str(work / 'dist'),
               '--workpath', str(work / 'work'), '--specpath', str(work),
               '--paths', str(source), '--paths', str(source / 'engine'),
               '--add-data', str(inventory) + ':models',
               '--add-data', str(source / 'clip/bpe_simple_vocab_16e6.txt.gz') + ':clip',
               '--add-data', str(source / 'clip/LICENSE') + ':clip']
    for module in ['ultralytics', 'cv2', 'easyocr', 'transformers']:
        command += ['--collect-data', module]
    command += ['--collect-submodules', 'onnx2torch']
    for module in ['IPython', 'notebook', 'jupyter', 'pytest', 'tensorflow', 'torchaudio',
                   'onnxruntime', 'insightface', 'whisper', 'uvicorn', 'fastapi', 'sqlalchemy']:
        command += ['--exclude-module', module]
    if system == 'darwin':
        command += ['--target-arch', 'x86_64' if machine == 'x64' else 'arm64']
    command += [str(source / 'worker.py')]
    subprocess.run(command, cwd=ROOT, check=True)
    candidate = work / 'dist/HideZImageEngine'
    destination.mkdir(parents=True, exist_ok=True)
    shutil.move(str(candidate), str(destination / 'image-engine'))
    engine = destination / 'image-engine'
    manifest = {'format': 1, 'platform': system, 'arch': machine, 'kind': 'frozen',
                'binary': 'HideZImageEngine.exe' if system == 'win32' else 'HideZImageEngine',
                'modelsRoot': '_internal/models', 'models': models,
                'python': platform.python_version(),
                'torch': importlib.metadata.version('torch')}
    (engine / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(engine)


if __name__ == '__main__':
    main()
