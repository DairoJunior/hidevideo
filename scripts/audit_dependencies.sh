#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUDIT_FILE="$(mktemp "${TMPDIR:-/tmp}/hidevideo-audit.XXXXXX")"
trap 'rm -f "$AUDIT_FILE"' EXIT

# pip-audit cannot resolve VCS packages. CLIP is separately protected by the
# full-SHA contract in tests/test_dependency_contract.py.
awk '!/git\+https:\/\/github.com\/openai\/CLIP.git@/' \
  "$PROJECT_DIR/requirements.txt" > "$AUDIT_FILE"

python -m pip_audit --no-deps --disable-pip -r "$AUDIT_FILE"
