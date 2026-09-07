"""How a verdict reaches the control plane, and what happens when it cannot.

The distinction under test is the one the module exists for: a callback that
failed because the control plane was briefly away is worth sending again, and a
callback that failed because the control plane refused it is not. Getting that
backwards is expensive in both directions — retrying a 401 turns a wrong token
into a slow wrong token, and giving up on a 502 throws away whatever work the
verdict was reporting.

The server here is a real one on loopback rather than a patched `urlopen`,
because what is being checked includes the request the control plane would
actually receive: the bearer token, the content type, and a body it can parse.
"""

import json
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

from engine.callbacks import (
    CallbackDeliveryError,
    CallbackRefused,
    deliver,
    deliver_best_effort,
)


class _ProgrammedHandler(BaseHTTPRequestHandler):
    """Answers with the next status in `statuses`, repeating the last one."""

    statuses = [200]
    received = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        _ProgrammedHandler.received.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "content_type": self.headers.get("Content-Type"),
                "body": json.loads(body) if body else None,
            }
        )
        index = min(len(_ProgrammedHandler.received) - 1, len(_ProgrammedHandler.statuses) - 1)
        status = _ProgrammedHandler.statuses[index]
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"detail": f"answered {status}"}).encode())

    def log_message(self, *_args):
        pass


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        _ProgrammedHandler.received = []
        _ProgrammedHandler.statuses = [200]
        self.server = HTTPServer(("127.0.0.1", 0), _ProgrammedHandler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        # Recorded rather than performed: the backoff is the thing being
        # asserted on, and sleeping through it would make this suite take
        # fifteen seconds to prove a number.
        self.slept = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def url(self, path="/internal/jobs/j-1/complete"):
        return f"http://127.0.0.1:{self.port}{path}"

    def deliver(self, **kwargs):
        kwargs.setdefault("token", "secret-abc")
        kwargs.setdefault("timeout", 5.0)
        kwargs.setdefault("sleep", self.slept.append)
        return deliver(self.url(), {"worker_id": "runpod-cpu-1"}, **kwargs)

    def test_a_verdict_that_lands_is_sent_once_and_carries_its_credentials(self):
        self.deliver()

        self.assertEqual(len(_ProgrammedHandler.received), 1)
        sent = _ProgrammedHandler.received[0]
        self.assertEqual(sent["authorization"], "Bearer secret-abc")
        self.assertEqual(sent["content_type"], "application/json")
        self.assertEqual(sent["body"], {"worker_id": "runpod-cpu-1"})
        self.assertEqual(self.slept, [], "a first-attempt success should not wait for anything")

    def test_a_control_plane_that_comes_back_is_waited_for(self):
        # Two 502s and then a 200 is a rollout: the machine that answers the
        # third request is not the one that refused the first.
        _ProgrammedHandler.statuses = [502, 502, 200]

        self.deliver()

        self.assertEqual(len(_ProgrammedHandler.received), 3)
        self.assertEqual(self.slept, [1.0, 2.0], "the wait should double between attempts")

    def test_a_rate_limit_is_transient(self):
        _ProgrammedHandler.statuses = [429, 200]

        self.deliver()

        self.assertEqual(len(_ProgrammedHandler.received), 2)

    def test_a_refusal_is_not_retried_and_says_what_it_was(self):
        # A wrong shared secret. Sending it four more times changes nothing
        # except how long it takes to find out.
        _ProgrammedHandler.statuses = [401]

        with self.assertRaises(CallbackRefused) as refused:
            self.deliver()

        self.assertEqual(len(_ProgrammedHandler.received), 1)
        self.assertEqual(self.slept, [])
        self.assertIn("401", str(refused.exception))
        # The body is read before the handle closes, so the reason survives.
        self.assertIn("answered 401", str(refused.exception))

    def test_a_control_plane_that_never_comes_back_raises_the_retryable_error(self):
        _ProgrammedHandler.statuses = [503]

        with self.assertRaises(CallbackDeliveryError):
            self.deliver(attempts=3)

        self.assertEqual(len(_ProgrammedHandler.received), 3)
        self.assertEqual(self.slept, [1.0, 2.0], "no wait after the last attempt")

    def test_the_two_failures_are_different_types(self):
        # The whole point of the module: exactly one of these is what
        # `retry_for` names in engine/runpod_handler.py, and Runpod matches it by exact
        # type. If CallbackRefused were a subclass of CallbackDeliveryError, a
        # 401 would still be terminal — but nothing would say so here.
        self.assertFalse(issubclass(CallbackRefused, CallbackDeliveryError))
        self.assertFalse(issubclass(CallbackDeliveryError, CallbackRefused))

    def test_progress_is_dropped_rather_than_raised(self):
        _ProgrammedHandler.statuses = [503]

        # No assertion beyond "it returns": a raise here would end a job that
        # was about to succeed, over a percentage.
        deliver_best_effort(self.url(), {"percent": 40}, token="secret-abc", timeout=5.0)

        self.assertEqual(len(_ProgrammedHandler.received), 1, "progress is not retried either")


class UnreachableTests(unittest.TestCase):
    """Nothing listening at all — the shape of a control plane that is down."""

    def setUp(self):
        # A port that was bound and then released: connecting to it is refused
        # rather than left hanging, which is what a stopped API looks like.
        server = HTTPServer(("127.0.0.1", 0), _ProgrammedHandler)
        self.port = server.server_address[1]
        server.server_close()
        self.slept = []

    def test_a_refused_connection_is_transient_and_then_exhausted(self):
        with self.assertRaises(CallbackDeliveryError) as failure:
            deliver(
                f"http://127.0.0.1:{self.port}/internal/uploads/u-1/validated",
                {"worker_id": "runpod-cpu-1"},
                token="secret-abc",
                timeout=1.0,
                attempts=2,
                sleep=self.slept.append,
            )

        self.assertEqual(self.slept, [1.0])
        self.assertIn("unreachable after 2 attempts", str(failure.exception))

    def test_the_error_is_not_a_urllib_error(self):
        # It has to be its own type. `retry_for` matches by exact type, so a
        # URLError escaping from here would be a retry nobody configured.
        with self.assertRaises(CallbackDeliveryError) as failure:
            deliver(
                f"http://127.0.0.1:{self.port}/internal/jobs/j-1/fail",
                {},
                token="t",
                timeout=1.0,
                attempts=1,
            )
        self.assertNotIsInstance(failure.exception, urllib.error.URLError)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
