#!/usr/bin/env bash
set -euo pipefail

exec /opt/venv/bin/python -m backend.runpod.handler
