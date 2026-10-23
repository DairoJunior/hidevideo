import asyncio
import json

import pytest

from backend import main as backend_main
from backend.runpod.bridge import make_claim
from backend.runpod.bridge_guard import RunPodBridgeGuardMiddleware


JOB_ID = "00000000-0000-0000-0000-000000000031"
SECRET = "bridge-guard-secret"
ATTEMPT_ID = "00000000-0000-0000-0000-000000000032"
PATH = f"/api/internal/runpod/jobs/{JOB_ID}/complete"


def _token():
    return make_claim(SECRET, JOB_ID, "gpu-video", ATTEMPT_ID)


def _run_request(*, method="POST", path=PATH, headers=(), body=b"payload", limit=32):
    received = []

    async def downstream(scope, receive, send):
        message = await receive()
        received.append(message)
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = RunPodBridgeGuardMiddleware(
        downstream,
        signing_secret=SECRET,
        max_multipart_bytes=limit,
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": list(headers),
        "client": ("127.0.0.1", 50000),
        "server": ("app.hidevideo.win", 443),
    }
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    messages = []

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(message for message in messages if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return start["status"], response_body, received


def _multipart_headers(*extra):
    return [
        (b"x-hidevideo-bridge-token", _token().encode()),
        (b"content-type", b"multipart/form-data; boundary=test"),
        *extra,
    ]


def test_invalid_token_is_rejected_before_multipart_body_is_read():
    status, body, received = _run_request(headers=[
        (b"x-hidevideo-bridge-token", b"invalid"),
        (b"content-type", b"multipart/form-data; boundary=test"),
        (b"content-length", b"7"),
    ])

    assert status == 401
    assert json.loads(body) == {"detail": "invalid_bridge_token"}
    assert received == []


def test_duplicate_token_header_is_rejected_before_body_is_read():
    status, _body, received = _run_request(headers=[
        (b"x-hidevideo-bridge-token", _token().encode()),
        (b"x-hidevideo-bridge-token", _token().encode()),
        (b"content-type", b"multipart/form-data; boundary=test"),
        (b"content-length", b"7"),
    ])

    assert status == 400
    assert received == []


def test_multipart_without_content_length_is_rejected_before_body_is_read():
    status, body, received = _run_request(headers=_multipart_headers())

    assert status == 411
    assert json.loads(body) == {"detail": "content_length_required"}
    assert received == []


@pytest.mark.parametrize("value", [b"", b"0", b"-1", b"+7", b"7.0", b"seven"])
def test_invalid_multipart_content_length_is_rejected(value):
    status, body, received = _run_request(
        headers=_multipart_headers((b"content-length", value))
    )

    assert status == 400
    assert json.loads(body) == {"detail": "invalid_content_length"}
    assert received == []


def test_duplicate_content_length_is_rejected():
    status, _body, received = _run_request(headers=_multipart_headers(
        (b"content-length", b"7"),
        (b"content-length", b"7"),
    ))

    assert status == 400
    assert received == []


def test_duplicate_content_type_cannot_bypass_multipart_limit():
    status, _body, received = _run_request(headers=[
        (b"x-hidevideo-bridge-token", _token().encode()),
        (b"content-type", b"application/octet-stream"),
        (b"content-type", b"multipart/form-data; boundary=test"),
        (b"content-length", b"33"),
    ], limit=32)

    assert status == 400
    assert received == []


def test_oversized_multipart_is_rejected_before_body_is_read():
    status, body, received = _run_request(
        headers=_multipart_headers((b"content-length", b"33")),
        limit=32,
    )

    assert status == 413
    assert json.loads(body) == {"detail": "bridge_payload_too_large"}
    assert received == []


def test_multipart_limit_is_configurable_from_environment(monkeypatch):
    monkeypatch.setenv("RUNPOD_BRIDGE_MAX_MULTIPART_BYTES", "6")

    status, body, received = _run_request(
        headers=_multipart_headers((b"content-length", b"7")),
        limit=None,
    )

    assert status == 413
    assert json.loads(body) == {"detail": "bridge_payload_too_large"}
    assert received == []


def test_valid_signed_multipart_reaches_downstream_and_can_read_body():
    status, body, received = _run_request(
        headers=_multipart_headers((b"content-length", b"7")),
    )

    assert status == 204
    assert body == b""
    assert received == [{"type": "http.request", "body": b"payload", "more_body": False}]


def test_signed_get_does_not_require_content_length():
    status, _body, received = _run_request(
        method="GET",
        path=f"/api/internal/runpod/jobs/{JOB_ID}/input",
        headers=[(b"x-hidevideo-bridge-token", _token().encode())],
        body=b"",
    )

    assert status == 204
    assert len(received) == 1


def test_non_bridge_request_is_not_subject_to_bridge_authentication():
    status, _body, received = _run_request(
        method="POST",
        path="/api/process",
        headers=[(b"content-type", b"multipart/form-data; boundary=test")],
    )

    assert status == 204
    assert len(received) == 1


def test_main_app_rejects_bridge_upload_before_consuming_body(monkeypatch):
    class AvailableMaintenance:
        @staticmethod
        def active():
            return False

    monkeypatch.setattr(backend_main, "_maintenance", AvailableMaintenance())
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": PATH,
        "raw_path": PATH.encode(),
        "query_string": b"",
        "headers": [
            (b"host", b"app.hidevideo.win"),
            (b"x-hidevideo-bridge-token", b"invalid"),
            (b"content-type", b"multipart/form-data; boundary=test"),
            (b"content-length", b"7"),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("app.hidevideo.win", 443),
    }
    receive_calls = 0

    async def receive():
        nonlocal receive_calls
        receive_calls += 1
        return {"type": "http.request", "body": b"payload", "more_body": False}

    messages = []

    async def send(message):
        messages.append(message)

    asyncio.run(backend_main.app(scope, receive, send))
    start = next(message for message in messages if message["type"] == "http.response.start")

    assert start["status"] == 401
    assert receive_calls == 0
