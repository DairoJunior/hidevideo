"""Verify a cached Electron release archive against its official checksum list."""
import hashlib
from pathlib import Path
import sys

archive, sums = map(Path, sys.argv[1:3])
name = sys.argv[3]
matches = [row.split()[0] for row in sums.read_text().splitlines()
           if len(row.split()) == 2 and row.split()[1].lstrip('*') == name]
if len(matches) != 1:
    raise SystemExit('Official Electron checksum missing or ambiguous.')
digest = hashlib.sha256()
with archive.open('rb') as source:
    for chunk in iter(lambda: source.read(1024 * 1024), b''):
        digest.update(chunk)
if digest.hexdigest() != matches[0]:
    raise SystemExit('Electron archive checksum mismatch.')
print('Official Electron release checksum: OK.')
