"""Require real offline processing with both frozen native image engines."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
target = sys.argv[1]
engine = ROOT / 'standalone/release/native-engines' / target / 'image-engine'
binary = engine / ('HideZImageEngine.exe' if target.startswith('win32') else 'HideZImageEngine')
fixture = ROOT / 'tests/fixtures/complete-input.jpg'
results = []
with tempfile.TemporaryDirectory(prefix='hidez-a\u00e7\u00e3o-\u6d4b\u8bd5-') as directory:
    work = Path(directory).resolve()
    environment = {**os.environ, 'HIDEZ_IMAGE_MODELS': str((engine / '_internal/models').resolve()),
                   'HIDEZ_IMAGE_WORKROOT': str(work), 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}
    # The worker must not accidentally import sources through the build environment.
    environment.pop('PYTHONPATH', None)
    environment.pop('PYTHONHOME', None)
    for mode in ('hide_image_1', 'hide_image_2'):
        output = work / (mode + '.png')
        request = {'op': 'process', 'input': str(fixture.resolve()), 'output': str(output),
                   'options': {'mode': mode, 'profile': 'fast'}}
        run = subprocess.run([str(binary.resolve())], input=json.dumps(request) + '\n',
                             text=True, encoding='utf-8', errors='replace', capture_output=True,
                             cwd=work, env=environment, timeout=180)
        messages = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
        if run.returncode or not messages or messages[-1].get('type') != 'result':
            print(run.stderr, file=sys.stderr)
            raise RuntimeError('Native worker did not complete: ' + mode + ': ' + run.stdout[-4000:])
        with Image.open(fixture) as a, Image.open(output) as b:
            if a.size != b.size or ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox() is None:
                raise RuntimeError('Native worker failed to change the pixels: ' + mode)
        results.append({'mode': mode, 'completed': True, 'bytes': output.stat().st_size,
                        'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                        'delivery': messages[-1]['data']['delivery']})
evidence = ROOT / '.verification'
evidence.mkdir(exist_ok=True)
(evidence / ('native-' + target + '.json')).write_text(json.dumps(results, indent=2) + '\n')
print(json.dumps(results), flush=True)
