"""Native desktop entry point for macOS and Windows packages."""

import json
import os
import secrets

from desktop.auth_client import DesktopAuthClient
from desktop.credential_store import create_credential_store
from desktop.launch_security import bootstrap_script
from desktop.paths import configure_runtime
from desktop.server import LOOPBACK_HOST, find_free_port, start_server, wait_until_ready


def authenticate_desktop(
    paths,
    *,
    client_factory=DesktopAuthClient,
    store_factory=create_credential_store,
):
    web_url = os.environ.get(
        "HIDEVIDEO_WEB_URL", "https://app.hidevideo.win"
    ).rstrip("/")
    store = store_factory(data_dir=paths.data_root)
    client = client_factory(web_url, credential_store=store)
    try:
        client.refresh()
    except Exception:
        client.login()
    user = client.current_user()
    public_user = {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "active": bool(user.get("active", True)),
        "allowed_modules": list(user.get("allowed_modules", [])),
    }
    os.environ["HIDEVIDEO_DESKTOP_USER_JSON"] = json.dumps(
        public_user, separators=(",", ":")
    )
    return client


def _establish_local_session(window, launch_secret):
    window.evaluate_js(bootstrap_script(launch_secret))


def main() -> None:
    paths = configure_runtime()
    auth_client = authenticate_desktop(paths)
    launch_secret = secrets.token_urlsafe(32)
    os.environ["HIDEVIDEO_DESKTOP_LAUNCH_TOKEN"] = launch_secret
    port = find_free_port()
    url = f"http://{LOOPBACK_HOST}:{port}/desktop-bootstrap"
    server, thread = start_server(port)
    os.environ.pop("HIDEVIDEO_DESKTOP_LAUNCH_TOKEN", None)
    try:
        wait_until_ready(url)
        import webview

        window = webview.create_window(
            "HideVideo", url, width=1280, height=860, min_size=(980, 700)
        )
        webview.start(_establish_local_session, window, launch_secret)
    finally:
        auth_client.access_token = None
        os.environ.pop("HIDEVIDEO_DESKTOP_USER_JSON", None)
        os.environ.pop("HIDEVIDEO_DESKTOP_LAUNCH_TOKEN", None)
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
