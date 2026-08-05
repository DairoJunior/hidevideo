"""Native desktop entry point for macOS and Windows packages."""

from desktop.paths import configure_runtime
from desktop.server import LOOPBACK_HOST, find_free_port, start_server, wait_until_ready


def main() -> None:
    configure_runtime()
    port = find_free_port()
    url = f"http://{LOOPBACK_HOST}:{port}/"
    server, thread = start_server(port)
    try:
        wait_until_ready(url)
        import webview

        webview.create_window("Hide Ads", url, width=1280, height=860, min_size=(980, 700))
        webview.start()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()

