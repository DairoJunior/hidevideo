"""One-shot loopback callback used by the system-browser login ceremony."""

import hmac
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class _CallbackHandler(BaseHTTPRequestHandler):
    server_version = "HideVideoLoopback/1"

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path != "/callback":
            self.send_error(404)
            return
        values = parse_qs(parsed.query, keep_blank_values=True)
        code = values.get("code", [""])[0]
        state = values.get("state", [""])[0]
        if len(code) < 40 or len(state) != 64:
            self.send_error(400)
            return
        try:
            self.server.callback_queue.put_nowait({"code": code, "state": state})
        except queue.Full:
            self.send_error(409)
            return
        body = "Autorização recebida. Você já pode voltar ao HideVideo Desktop.".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        return


class LoopbackCallbackListener:
    def __init__(self):
        self._server = None
        self._thread = None
        self._queue = queue.Queue(maxsize=1)
        self.callback_uri = None

    def start(self):
        if self._server is not None:
            raise RuntimeError("listener_already_started")
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _CallbackHandler)
        self._server.callback_queue = self._queue
        port = self._server.server_address[1]
        self.callback_uri = f"http://127.0.0.1:{port}/callback"
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="hidevideo-auth-callback",
            daemon=True,
        )
        self._thread.start()
        return self.callback_uri

    def wait(self, expected_state, timeout=60):
        result = self._queue.get(timeout=timeout)
        if not hmac.compare_digest(result["state"], expected_state):
            raise ValueError("state_mismatch")
        return result

    def close(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
