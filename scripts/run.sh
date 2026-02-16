#!/bin/bash
# Run the Adversarial Video Perturbation Tool

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$PROJECT_DIR/venv"

# Check if venv exists
if [ ! -d "$VENV_DIR" ]; then
    echo "Virtual environment not found. Run setup.sh first:"
    echo "  ./scripts/setup.sh"
    exit 1
fi

# Activate venv
source "$VENV_DIR/bin/activate"

echo "============================================"
echo "  Adversarial Video Perturbation Tool"
echo "============================================"
echo ""
echo "  Server: http://localhost:8000"
echo "  Press Ctrl+C to stop"
echo ""

# Run from project root so imports work
cd "$PROJECT_DIR"
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --log-level info
