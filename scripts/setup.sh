#!/bin/bash
# Setup script for Adversarial Video Perturbation Tool
# Creates virtual environment and installs all dependencies

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_DIR/backend"
VENV_DIR="$PROJECT_DIR/venv"

echo "============================================"
echo "  Adversarial Video Perturbation Tool Setup"
echo "============================================"
echo ""

# Check Python version
echo "[1/5] Checking Python..."
if command -v python3 &>/dev/null; then
    PYTHON=python3
elif command -v python &>/dev/null; then
    PYTHON=python
else
    echo "ERROR: Python not found. Install Python 3.10+."
    exit 1
fi

PY_VERSION=$($PYTHON --version 2>&1)
echo "  Found: $PY_VERSION"

# Check ffmpeg
echo "[2/5] Checking ffmpeg..."
if command -v ffmpeg &>/dev/null; then
    echo "  Found: $(ffmpeg -version 2>&1 | head -1)"
else
    echo "  WARNING: ffmpeg not found. Audio muxing will not work."
    echo "  Install with: brew install ffmpeg"
fi

# Create virtual environment
echo "[3/5] Creating virtual environment..."
if [ -d "$VENV_DIR" ]; then
    echo "  Virtual environment already exists. Skipping creation."
else
    $PYTHON -m venv "$VENV_DIR"
    echo "  Created at: $VENV_DIR"
fi

# Activate venv
source "$VENV_DIR/bin/activate"

# Keep the pip bundled with the selected Python runtime. Dependency tooling is
# upgraded only through a reviewed, explicitly pinned change.
echo "[4/5] Using bundled pip..."
python -m pip --version

# Install dependencies
echo "[5/5] Installing dependencies..."
python -m pip install -r "$BACKEND_DIR/requirements.txt"

echo ""
echo "============================================"
echo "  Setup complete!"
echo "============================================"
echo ""
echo "To start the tool:"
echo "  ./scripts/run.sh"
echo ""
echo "Or manually:"
echo "  source venv/bin/activate"
echo "  cd $PROJECT_DIR"
echo "  python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000"
echo ""
echo "Then open: http://localhost:8000"
echo ""
