"""FastAPI application entry point."""

import asyncio
import html
import logging
import os
from urllib.parse import urlsplit
import sys
from pathlib import Path

# Ensure project root is in path
project_root = str(Path(__file__).parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from backend.environment_policy import validate_environment

validate_environment()

# Ensure ~/.local/bin is in PATH (for ffmpeg)
local_bin = str(Path.home() / ".local" / "bin")
if local_bin not in os.environ.get("PATH", ""):
    os.environ["PATH"] = local_bin + os.pathsep + os.environ.get("PATH", "")

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, JSONResponse
from backend.auth.public_assets import PublicAssets
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.api.routes_auth import router as auth_router
from backend.api.routes_desktop_auth import router as desktop_auth_router
from backend.api.routes_upload import router as upload_router
from backend.api.routes_multipart_upload import router as multipart_upload_router
from backend.api.routes_process import router as process_router
from backend.api.routes_results import router as results_router
from backend.api.routes_export import router as export_router
from backend.api.websocket_progress import router as ws_router
from backend.api.routes_health import router as health_router
from backend.api.routes_workers import router as workers_router
from backend.api.routes_runtime import router as runtime_router
from backend.api.routes_billing import router as billing_router
from backend.api.routes_admin_models import router as admin_models_router
from backend.api.routes_runpod_bridge import router as runpod_bridge_router
from backend.runpod.bridge_guard import RunPodBridgeGuardMiddleware
from backend.auth import settings
from backend.auth.loopback_guard import LoopbackGuardMiddleware
from backend.auth.dependencies import ensure_initial_admin, get_current_user
from backend.persistence.database import get_database
from backend.persistence.maintenance import MaintenanceController, is_maintenance_exempt
from backend.web.cache_policy import cache_control_for_request, edge_cache_control_for_request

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
app.add_middleware(RunPodBridgeGuardMiddleware)

_allowed_hosts = [
    host.strip()
    for host in os.environ.get(
        "ADVERSARIAL_VIDEO_ALLOWED_HOSTS",
        "app.hidevideo.win,hidevideo.pro,www.hidevideo.pro,127.0.0.1,localhost",
    ).split(",")
    if host.strip()
]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)

_desktop_launch_secret = os.environ.get("HIDEVIDEO_DESKTOP_LAUNCH_TOKEN", "")
if _desktop_launch_secret:
    app.add_middleware(
        LoopbackGuardMiddleware,
        launch_secret=_desktop_launch_secret,
        allowed_host="127.0.0.1",
    )

# CORS. With credentialed cookies, wildcard origins are unsafe, so restrict to
# explicit local origins (override via ADVERSARIAL_VIDEO_ALLOWED_ORIGINS,
# comma-separated).
_default_origins = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
]
_env_origins = os.environ.get("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS", "").strip()
allowed_origins = (
    [o.strip() for o in _env_origins.split(",") if o.strip()]
    if _env_origins
    else _default_origins
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_maintenance = None


@app.middleware("http")
async def database_maintenance(request, call_next):
    global _maintenance
    if is_maintenance_exempt(request.url.path):
        return await call_next(request)
    if _maintenance is None:
        try:
            _maintenance = MaintenanceController(get_database())
        except Exception:
            _maintenance = False
    unavailable = _maintenance is False or _maintenance.active()
    if unavailable:
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"detail": "Estamos em manutenção de segurança. Tente novamente em alguns minutos."},
                status_code=503,
            )
        maintenance_page = Path(__file__).parent.parent / "frontend" / "maintenance.html"
        return FileResponse(maintenance_page, status_code=503)
    return await call_next(request)

# --- security headers ----------------------------------------------------
# Content Security Policy. Scripts/styles are local, but the pages use inline
# <script>/<style> and inline handlers, so 'unsafe-inline' is required to
# avoid breaking the UI. Videos/previews and the locally generated 2FA QR use
# blob:/data:. WebSocket + fetch stay on the same origin.
_r2_endpoint = os.environ.get("R2_ENDPOINT_URL", "").strip()
_r2_url = urlsplit(_r2_endpoint)
_r2_connect_origin = (
    f" {_r2_url.scheme}://{_r2_url.netloc}"
    if _r2_url.scheme == "https" and _r2_url.netloc else ""
)
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://challenges.cloudflare.com; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    f"connect-src 'self' https://challenges.cloudflare.com{_r2_connect_origin}; "
    "frame-src https://challenges.cloudflare.com; "
    "font-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


@app.middleware("http")
async def security_headers(request, call_next):
    """Add defensive HTTP security headers to every response.

    Mitigates clickjacking (frame-ancestors / X-Frame-Options), MIME sniffing
    (X-Content-Type-Options) and referrer leakage. HSTS is only emitted when
    the app is served over HTTPS (i.e. cookies are marked Secure), so local
    HTTP development is not broken.
    """
    response = await call_next(request)
    response.headers["Cache-Control"] = cache_control_for_request(
        request.url.path,
        request.url.query,
        bool(request.cookies.get(settings.COOKIE_NAME)),
    )
    edge_policy = edge_cache_control_for_request(request.url.path)
    if edge_policy:
        response.headers["CDN-Cache-Control"] = edge_policy
        response.headers["Cloudflare-CDN-Cache-Control"] = edge_policy
    response.headers["Content-Security-Policy"] = _CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if settings.COOKIE_SECURE:
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains"
        )
    return response


# Auth dependency applied to all protected API routers. Requires a valid session.
_auth = [Depends(get_current_user)]

# Public auth routes (login/logout/me/2fa/user-mgmt handle their own checks).
app.include_router(auth_router)
app.include_router(desktop_auth_router)
app.include_router(health_router)
app.include_router(workers_router)
app.include_router(billing_router)
app.include_router(admin_models_router)
app.include_router(runpod_bridge_router)

# Protected API routes (require authentication).
app.include_router(upload_router, dependencies=_auth)
app.include_router(multipart_upload_router, dependencies=_auth)
app.include_router(process_router, dependencies=_auth)
app.include_router(runtime_router, dependencies=_auth)
app.include_router(results_router, dependencies=_auth)
app.include_router(export_router, dependencies=_auth)
app.include_router(ws_router)  # WebSocket auth handled within the handler

# Serve frontend static files
frontend_dir = Path(
    os.environ.get(
        "ADVERSARIAL_VIDEO_FRONTEND_DIR",
        Path(os.environ.get("ADVERSARIAL_VIDEO_RESOURCE_DIR", Path(__file__).parent.parent))
        / "frontend",
    )
)

if frontend_dir.exists():
    from fastapi import Request
    from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

    from backend.auth.dependencies import get_optional_user
    from backend.auth.page_filter import render_index_html

    _login_page = frontend_dir / "login.html"
    _admin_page = frontend_dir / "admin.html"
    _index_page = frontend_dir / "index.html"
    _service_worker = frontend_dir / "service-worker.js"

    @app.get("/service-worker.js", include_in_schema=False)
    async def service_worker():
        return FileResponse(
            _service_worker,
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/"},
        )

    @app.get("/login", include_in_schema=False)
    @app.get("/login.html", include_in_schema=False)
    async def login_page(request: Request):
        # Already-authenticated users skip the login screen.
        if get_optional_user(request):
            return RedirectResponse(url="/", status_code=302)
        site_key = os.environ.get("TURNSTILE_SITE_KEY", "").strip()
        turnstile_required = os.environ.get("TURNSTILE_REQUIRED", "0").strip().lower() in {
            "1", "true", "yes",
        }
        if not site_key or not turnstile_required:
            return FileResponse(_login_page)
        page = _login_page.read_text(encoding="utf-8")
        page = page.replace(
            '<meta name="turnstile-site-key" content="">',
            f'<meta name="turnstile-site-key" content="{html.escape(site_key, quote=True)}">',
            1,
        )
        return HTMLResponse(page)

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    async def index_page(request: Request):
        # Gate the main app: unauthenticated users go to the login screen.
        user = get_optional_user(request)
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        # Filter the page server-side so a non-admin never even receives the
        # sensitive (admin-only) content in the HTML source.
        html = _index_page.read_text(encoding="utf-8")
        return HTMLResponse(render_index_html(html, user))

    @app.get("/admin", include_in_schema=False)
    @app.get("/admin.html", include_in_schema=False)
    async def admin_page(request: Request):
        user = get_optional_user(request)
        if not user:
            return RedirectResponse(url="/login", status_code=302)
        if not user.is_admin:
            # Non-admins never even receive the admin page HTML.
            return RedirectResponse(url="/", status_code=302)
        return FileResponse(_admin_page)

    # HTML templates must go through the authenticated/filtering routes,
    # including when a URL uses aliases or dot segments within the asset tree.
    app.mount(
        "/", PublicAssets(directory=str(frontend_dir), html=False), name="frontend"
    )


async def _cleanup_loop():
    """Background janitor: periodically remove old finished jobs and their
    uploads so storage does not grow unbounded (DoS protection)."""
    from backend.config import CLEANUP_INTERVAL_SEC, JOB_RETENTION_SEC, UPLOAD_DIR
    from backend.core.job_manager import job_manager
    from backend.storage.file_store import file_store
    from backend.storage.resumable_upload import ResumableUploadService
    from backend.config import DIRECT_R2_UPLOAD_ENABLED
    from backend.storage.multipart_upload import MultipartUploadService
    from backend.storage.object_store import ObjectStore
    from datetime import datetime, timezone
    resumable = ResumableUploadService(
        file_store.repository, UPLOAD_DIR, object_store=file_store.object_store
    )

    while True:
        try:
            await asyncio.sleep(CLEANUP_INTERVAL_SEC)
            removed = job_manager.cleanup_old_jobs(JOB_RETENTION_SEC)
            removed_partials = resumable.cleanup_expired(datetime.now(timezone.utc))
            removed_multipart = 0
            if DIRECT_R2_UPLOAD_ENABLED:
                try:
                    removed_multipart = MultipartUploadService(
                        file_store.repository, ObjectStore.from_environment()
                    ).cleanup_expired(datetime.now(timezone.utc), limit=100)
                except Exception as error:
                    logger.warning("Multipart janitor unavailable: %s", type(error).__name__)
            if removed:
                logger.info("Janitor removed %d old job(s).", removed)
            if removed_partials:
                logger.info("Janitor removed %d abandoned upload(s).", removed_partials)
            if removed_multipart:
                logger.info("Janitor aborted %d abandoned multipart upload(s).", removed_multipart)
        except asyncio.CancelledError:
            break
        except Exception as e:  # never let the janitor crash the loop
            logger.warning("Janitor error: %s", e)


@app.on_event("startup")
async def startup_event():
    """Initialize device and pre-load models on startup."""
    logger.info("Starting Adversarial Video Perturbation Tool...")

    from backend.core.device import get_device
    device = get_device()
    logger.info(f"Compute device: {device}")

    # Seed the first admin account if the user store is empty.
    try:
        ensure_initial_admin()
        from backend.core.job_manager import job_manager
        interrupted = job_manager.interrupt_stale_jobs()
        if interrupted:
            logger.warning("Marked %d stale job(s) interrupted after restart.", interrupted)
    except Exception as exc:
        logger.error("Database unavailable at startup; security maintenance active: %s", exc)

    # Start the background storage janitor.
    app.state.cleanup_task = asyncio.create_task(_cleanup_loop())

    # Optionally pre-load models
    # Uncomment to load models at startup (takes ~10-15s but speeds up first job):
    # from backend.models.model_cache import get_yolo_model, get_clip_model
    # get_yolo_model()
    # get_clip_model()
    # logger.info("Models pre-loaded")


@app.on_event("shutdown")
async def shutdown_event():
    logger.info("Shutting down...")
    from backend.api.routes_process import shutdown_pipeline_executor
    shutdown_pipeline_executor()
    task = getattr(app.state, "cleanup_task", None)
    if task is not None:
        task.cancel()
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
