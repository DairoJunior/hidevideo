"""Download the three exact r5 artifacts with the user's GitHub CLI session."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parent
REPO = 'DairoJunior/hidevideo'


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    gh = shutil.which('gh')
    if not gh:
        raise RuntimeError('O cliente oficial gh não foi encontrado neste Terminal.')
    evidence = json.loads((ROOT / 'refresh-2026-11-27.json').read_text())
    entries = evidence['installers']
    if len(entries) != 3 or evidence['source_commit'] != 'c2286ea64a1d4ff9752ec97b468af3f50dc25bf8':
        raise RuntimeError('O registro desta geração não corresponde aos três instaladores esperados.')
    environment = os.environ.copy()
    environment.pop('GH_DEBUG', None)
    status = subprocess.run([gh, 'auth', 'status', '--hostname', 'github.com'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=environment)
    if status.returncode:
        print('Entre na conta DairoJunior pelo fluxo oficial do GitHub que será aberto.', flush=True)
        subprocess.run([gh, 'auth', 'login', '--hostname', 'github.com', '--web', '--skip-ssh-key'],
                       check=True, env=environment)
    cache = ROOT / 'ZIPs-r5'
    cache.mkdir(exist_ok=True)
    verified = []
    for index, item in enumerate(entries, 1):
        archive = cache / Path(item['archive']).name
        print('\n%d/3 — %s' % (index, item['label']), flush=True)
        valid = archive.is_file() and archive.stat().st_size == item['archive_bytes'] and sha256(archive) == item['archive_sha256']
        if not valid:
            partial = archive.with_suffix('.zip.partial')
            for attempt in range(1, 4):
                print('Baixando o pacote completo, tentativa %d/3…' % attempt, flush=True)
                with partial.open('wb') as output:
                    result = subprocess.run([gh, 'api', '--hostname', 'github.com', '--method', 'GET',
                                             'repos/%s/actions/artifacts/%d/zip' % (REPO, item['artifact_id'])],
                                            stdout=output, env=environment)
                valid = result.returncode == 0 and partial.stat().st_size == item['archive_bytes'] and sha256(partial) == item['archive_sha256']
                if valid:
                    if archive.exists():
                        raise RuntimeError('Há um ZIP diferente com este nome. Preserve-o e escolha outra pasta: ' + str(archive))
                    partial.rename(archive)
                    break
                if attempt == 3:
                    raise RuntimeError('O download não concluiu ou não passou pelo SHA-256. Nenhum instalador incompleto foi aceito.')
                time.sleep(3)
        name = item['installer']
        allowed = {name, name + '.sha256'}
        if item['target'].startswith('darwin-'):
            allowed.add(name + '.json')
        with zipfile.ZipFile(archive) as zipped:
            members = [i for i in zipped.infolist() if not i.is_dir()]
            if len(members) != len(allowed) or {Path(i.filename).name for i in members} != allowed:
                raise RuntimeError('O conteúdo do ZIP não corresponde ao inventário esperado.')
            if any(((i.external_attr >> 16) & 0o170000) == 0o120000 for i in members) or zipped.testzip() is not None:
                raise RuntimeError('O ZIP não passou pela conferência de integridade.')
            with tempfile.TemporaryDirectory(prefix='conferencia-r5-', dir=ROOT) as temporary:
                stage = Path(temporary)
                for member in members:
                    with zipped.open(member) as reader, (stage / Path(member.filename).name).open('xb') as writer:
                        shutil.copyfileobj(reader, writer, 8 * 1024 * 1024)
                installer = stage / name
                digest = sha256(installer)
                expected = (stage / (name + '.sha256')).read_text().split()[0]
                if digest != expected or installer.stat().st_size <= 1_000_000_000:
                    raise RuntimeError('O instalador não passou pela conferência de SHA-256/tamanho.')
                if item['target'].startswith('darwin-'):
                    metadata = json.loads((stage / (name + '.json')).read_text())
                    if metadata['sha256'] != digest or metadata['models'] != 8:
                        raise RuntimeError('Metadados do motor não correspondem ao pacote.')
                    subprocess.run(['/usr/bin/hdiutil', 'verify', str(installer)], check=True)
                else:
                    with installer.open('rb') as stream:
                        if stream.read(2) != b'MZ':
                            raise RuntimeError('O arquivo Windows não é um executável válido.')
                size = installer.stat().st_size
                for source in stage.iterdir():
                    destination = ROOT / source.name
                    if destination.exists():
                        if not destination.is_file() or sha256(destination) != sha256(source):
                            raise RuntimeError('Um arquivo diferente já existe no destino; ele foi preservado: ' + str(destination))
                    else:
                        source.rename(destination)
                verified.append({'file': name, 'bytes': size, 'sha256': digest, 'target': item['target']})
                print('Instalador salvo e verificado: ' + name, flush=True)
    (ROOT / 'INSTALADORES-VERIFICADOS.json').write_text(json.dumps(verified, indent=2) + '\n')
    print('\nOs três instaladores completos estão disponíveis em:\n' + str(ROOT), flush=True)
    subprocess.run(['/usr/bin/open', str(ROOT)], check=False)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        print('\nNão foi possível concluir: ' + str(error), file=sys.stderr, flush=True)
        sys.exit(1)
