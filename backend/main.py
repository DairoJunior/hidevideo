"""FastAPI application entry point."""

import logging
import os
import sys
from pathlib import Path

# Ensure project root is in path
project_root = str(Path(__file__).parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

# Ensure ~/.local/bin is in PATH (for ffmpeg)
local_bin = str(Path.home() / ".local" / "bin")
if local_bin not in os.environ.get("PATH", ""):
    os.environ["PATH"] = local_bin + os.pathsep + os.environ.get("PATH", "")

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes_upload import router as upload_router
from backend.api.routes_process import router as process_router
from backend.api.routes_results import router as results_router
from backend.api.routes_export import router as export_router
from backend.api.websocket_progress import router as ws_router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

# Create app
app = FastAPI(
    title="Adversarial Video Perturbation Tool",
    description="Educational tool for adversarial perturbation research on videos",
    version="1.0.0",
)

# CORS (allow local frontend)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routes
app.include_router(upload_router)
app.include_router(process_router)
app.include_router(results_router)
app.include_router(export_router)
app.include_router(ws_router)

# Serve frontend static files
frontend_dir = Path(__file__).parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


@app.on_event("startup")
async def startup_event():
    """Initialize device and pre-load models on startup."""
    logger.info("Starting Adversarial Video Perturbation Tool...")

    from backend.core.device import get_device
    device = get_device()
    logger.info(f"Compute device: {device}")

    # Optionally pre-load models
    # Uncomment to load models at startup (takes ~10-15s but speeds up first job):
    # from backend.models.model_cache import get_yolo_model, get_clip_model
    # get_yolo_model()
    # get_clip_model()
    # logger.info("Models pre-loaded")


@app.on_event("shutdown")
async def shutdown_event():
    logger.info("Shutting down...")
    from backend.models.model_cache import unload_models
    unload_models()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
