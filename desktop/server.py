"""Run the embedded FastAPI server on a private loopback port."""

import socket
import threading
import time
import urllib.request


LOOPBACK_HOST = "127.0.0.1"


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((LOOPBACK_HOST, 0))
        return int(sock.getsockname()[1])


def wait_until_ready(url: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as response:
                if response.status < 500:
                    return
        except Exception as exc:  # Server startup has several transient failures.
            last_error = exc
        time.sleep(0.1)
    raise RuntimeError("O servidor local não iniciou dentro do prazo") from last_error


def start_server(port: int):
    import uvicorn

    from backend.main import app

    config = uvicorn.Config(app, host=LOOPBACK_HOST, port=port, log_level="info")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="hide-ads-server", daemon=True)
    thread.start()
    return server, thread

