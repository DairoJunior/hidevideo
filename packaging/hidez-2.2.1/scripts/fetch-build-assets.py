"""Fetch public model assets; accept only the exact bytes in the reviewed inventory."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / 'standalone/image-engine/modelos-desabilitados'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def download(url, destination, expected=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and expected and digest(destination) == expected:
        return
    partial = destination.with_name(destination.name + '.part')
    try:
        with urlopen(Request(url, headers={'User-Agent': 'HIDE-Z-build/2.2.1'}), timeout=180) as response, partial.open('wb') as out:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 1_000_000_000:
                    raise ValueError('Download exceeds the build asset limit.')
                out.write(chunk)
        if expected and digest(partial) != expected:
            raise ValueError('Checksum mismatch: ' + destination.name)
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def main():
    models = json.loads((INVENTORY / 'manifesto.json').read_text())['models']
    checks = {item['file']: item for item in models}
    # Validate committed JSON before downloading large weights. Git checkout must
    # retain LF bytes on Windows, since these files have canonical hashes too.
    for item in models:
        if item['file'].endswith('.json'):
            file = INVENTORY / item['file']
            if file.stat().st_size != item['bytes'] or digest(file) != item['sha256']:
                raise ValueError('Committed model configuration differs: ' + item['file'])
    direct = {
        'yolo/yolov8n.pt': 'https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt',
        'clip/ViT-B-32.pt': 'https://openaipublic.azureedge.net/clip/models/40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af/ViT-B-32.pt',
        'nsfw/model.safetensors': 'https://huggingface.co/Falconsai/nsfw_image_detection/resolve/main/model.safetensors',
    }
    for name, url in direct.items():
        print('Downloading ' + name, flush=True)
        download(url, INVENTORY / name, checks[name]['sha256'])
    archives = [
        ('https://github.com/deepinsight/insightface/releases/download/model-zoo/antelopev2.zip',
         '8e182f14fc6e80b3bfa375b33eb6cff7ee05d8ef7633e738d1c89021dcf0c5c5',
         {'face/glintr100.onnx': 'glintr100.onnx', 'face/scrfd_10g_bnkps.onnx': 'scrfd_10g_bnkps.onnx'}),
        ('https://github.com/JaidedAI/EasyOCR/releases/download/pre-v1.1.6/craft_mlt_25k.zip',
         None, {'ocr/craft_mlt_25k.pth': 'craft_mlt_25k.pth'}),
    ]
    with tempfile.TemporaryDirectory(prefix='hidez-public-models-') as directory:
        for i, (url, checksum, members) in enumerate(archives):
            archive = Path(directory) / (str(i) + '.zip')
            download(url, archive, checksum)
            with zipfile.ZipFile(archive) as packed:
                for target, basename in members.items():
                    entries = [x for x in packed.namelist() if Path(x).name == basename]
                    if len(entries) != 1:
                        raise ValueError('Missing or ambiguous model: ' + basename)
                    destination = INVENTORY / target
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    # Read only approved members, never extract arbitrary archive paths.
                    with packed.open(entries[0]) as source, destination.open('wb') as out:
                        shutil.copyfileobj(source, out)
                    if digest(destination) != checks[target]['sha256']:
                        raise ValueError('Model checksum mismatch: ' + target)
    for item in models:
        model = INVENTORY / item['file']
        if model.stat().st_size != item['bytes'] or digest(model) != item['sha256']:
            raise ValueError('Model differs from inventory: ' + item['file'])
    download('https://raw.githubusercontent.com/openai/CLIP/main/clip/bpe_simple_vocab_16e6.txt.gz',
             ROOT / 'standalone/image-engine/source/clip/bpe_simple_vocab_16e6.txt.gz',
             '924691ac288e54409236115652ad4aa250f48203de50a9e4722a6ecd48d6804a')
    download('https://raw.githubusercontent.com/nenadmarkus/pico/7d550c78b2c31a4e1dfc5bcdfe9da013297b5cc8/rnt/cascades/facefinder',
             ROOT / 'standalone/product/pico/facefinder.bin',
             'd8014993e7298c7b1865d1f8b855d6dbf4ec5c808bf879e2091ab6837abf90cd')
    print('Eight model files, tokenizer and face detector verified.', flush=True)


if __name__ == '__main__':
    main()
