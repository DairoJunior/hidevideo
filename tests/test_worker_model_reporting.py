"""What a DB-less worker reports about its models, and when it refuses to run.

Deliberately not in tests/test_beam_app.py: that file skips whenever
runpod-client is absent, which is everywhere except a deploy box, and a
fail-closed readiness gate is not something to leave untested outside one
machine. `engine.models.readiness_reporter` imports nothing but the standard
library for exactly that reason, so this runs where the rest of the suite runs.

The second class compares the vocabulary with the Go route's, the way
tests/test_hubla_webhook_go_contract.py does for the webhook. Both stacks write
`worker_model_inventory` and the operator panel reads it without knowing which
one produced a row, so a state or a column bound that drifts is not a test
failure anywhere else: it is a Runpod container whose report Go refuses while
Python would have recorded it, discovered as an empty inventory.
"""

import json
import pathlib
import re
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from engine.models.readiness_reporter import HttpModelRepository, ModelReleaseRejected

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_GO_ROUTE = _ROOT / "go" / "internal" / "httpapi" / "internal_workers.go"
_GO_STORE = _ROOT / "go" / "internal" / "admin" / "admin.go"


class _ReportHandler(BaseHTTPRequestHandler):
    received = []
    status = 200
    answer = {"recorded": 1, "release_active": True}

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        _ReportHandler.received.append((self.path, dict(self.headers), body))
        payload = json.dumps(_ReportHandler.answer).encode("utf-8")
        self.send_response(_ReportHandler.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class HttpModelRepositoryTests(unittest.TestCase):
    def setUp(self):
        _ReportHandler.received = []
        _ReportHandler.status = 200
        _ReportHandler.answer = {"recorded": 1, "release_active": True}
        self.server = HTTPServer(("127.0.0.1", 0), _ReportHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.repository = HttpModelRepository(
            base_url=f"http://127.0.0.1:{self.port}",
            token="secret-abc",
            release="2026.08.22.1",
            timeout=5.0,
        )

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _record(self, **overrides):
        arguments = {
            "worker_id": "runpod-cuda-1",
            "release_id": "2026.08.22.1",
            "model_key": "open-nsfw-weights",
            "version": "2026.08.22.1",
            "state": "warming",
            "observed_sha256": "a" * 64,
        }
        arguments.update(overrides)
        self.repository.record_worker_state(**arguments)

    def test_a_report_posts_the_shape_the_go_route_accepts(self):
        # The wire contract. If it drifts, Go answers 400 and every gated
        # container refuses to start.
        self._record()

        path, headers, body = _ReportHandler.received[0]
        self.assertEqual(path, "/internal/workers/runpod-cuda-1/models")
        self.assertEqual(headers["Authorization"], "Bearer secret-abc")
        self.assertEqual(body["release"], "2026.08.22.1")
        self.assertEqual(body["artifacts"], [{
            "model_key": "open-nsfw-weights",
            "version": "2026.08.22.1",
            "state": "warming",
            "message": "",
            "observed_sha256": "a" * 64,
            "verified": False,
        }])

    def test_the_verified_flag_is_the_presence_of_a_timestamp(self):
        # The row's clock belongs to whichever tier writes it, so the worker
        # sends the fact and not the time. prepare_worker_models passes
        # verified_at only on the ready pass, and that is what has to survive.
        self._record(state="ready", verified_at="2026-08-25T12:00:00+00:00")

        _, _, body = _ReportHandler.received[0]
        self.assertTrue(body["artifacts"][0]["verified"])
        self.assertNotIn("verified_at", body["artifacts"][0])

    def test_an_absent_message_is_sent_as_an_empty_string(self):
        # The column is NOT NULL with a '' default, and Python's
        # bounded_worker_message turns None into ''. Sending null would be a
        # write Go has to defend against for no reason.
        self._record(message=None, observed_sha256=None)

        _, _, body = _ReportHandler.received[0]
        self.assertEqual(body["artifacts"][0]["message"], "")
        self.assertEqual(body["artifacts"][0]["observed_sha256"], "")

    def test_the_path_it_posts_to_is_the_one_the_go_route_registers(self):
        # The two halves of this endpoint sit on either side of an HTTP boundary
        # and were written separately: the engine builds the URL as an f-string,
        # Go registers it as a ServeMux pattern. Nothing else compares them, so
        # a rename on either side stays invisible until a gated container 404s
        # on its way up — and readiness_reporter reads any 4xx as a refusal, so
        # the symptom is a pool that will not start rather than a missing row.
        self._record()

        path, _, _ = _ReportHandler.received[0]
        registered = re.search(
            r'mux\.Handle\("POST (/internal/workers/\{\w+\}/models)"',
            _GO_ROUTE.read_text(encoding="utf-8"),
        )
        self.assertIsNotNone(registered, "the worker model route is no longer registered")
        # The wildcard's own name is Go's business — it is read back by
        # r.PathValue on that side and never appears on the wire. The literal
        # segments around it are the contract.
        self.assertEqual(
            re.sub(r"/internal/workers/[^/]+/models", "/internal/workers/{}/models", path),
            re.sub(r"\{\w+\}", "{}", registered.group(1)),
        )

    def test_a_worker_id_that_needs_quoting_still_reaches_the_route(self):
        # HIDEVIDEO_WORKER_ID is operator input; a slash in it would otherwise
        # post to a path that does not exist and read as a refusal.
        self._record(worker_id="runpod cuda/1")

        path, _, _ = _ReportHandler.received[0]
        self.assertEqual(path, "/internal/workers/runpod%20cuda%2F1/models")

    def test_an_undeliverable_report_does_not_block_a_ready_container(self):
        # A container that has verified and warmed its weights can process
        # work. Losing the report is an operator-panel outage; refusing to run
        # over it would be a fleet-wide one, and the next container start
        # supersedes the missing row anyway.
        _ReportHandler.status = 503
        self._record()

        unreachable = HttpModelRepository(
            base_url="http://127.0.0.1:1", token="t", release="2026.08.22.1", timeout=1.0,
        )
        unreachable.record_worker_state(
            worker_id="runpod-cuda-1", release_id="2026.08.22.1",
            model_key="clip-vit-b-32", version="2026.08.22.1", state="ready",
            verified_at="2026-08-25T12:00:00+00:00",
        )

    def test_a_refused_report_blocks_the_container(self):
        # A 4xx is the control plane understanding the report and saying no:
        # an unknown release, a state it does not admit, a shared secret it
        # does not accept. The last one also means this container could not
        # report a job's completion, so anything it processed would be lost —
        # it must not claim work.
        for status in (400, 401, 404, 409):
            with self.subTest(status=status):
                _ReportHandler.status = status
                with self.assertRaises(ModelReleaseRejected):
                    self._record()

    def test_a_release_the_control_plane_has_retired_blocks_the_container(self):
        # The row is still written — that is how an operator sees the container
        # running the wrong weights — and the container is told, because it is
        # the only party that can decline to claim tasks over them.
        _ReportHandler.answer = {"recorded": 1, "release_active": False}

        with self.assertRaises(ModelReleaseRejected):
            self._record()

    def test_an_answer_without_the_flag_is_treated_as_active(self):
        # A rolling deploy of the control plane must not brick the fleet over a
        # field the old build does not send yet.
        _ReportHandler.answer = {"recorded": 1}
        self._record()

    def test_the_release_it_claims_is_the_one_it_was_configured_with(self):
        # active_release() is the container's own claim, and the gate compares
        # it against the manifest baked into the image — two independently set
        # things, which is the deploy mistake it exists to catch.
        self.assertEqual(
            self.repository.active_release(),
            {"id": "2026.08.22.1", "release": "2026.08.22.1"},
        )


class GoContractTests(unittest.TestCase):
    def test_both_stacks_admit_the_same_worker_states(self):
        from backend.models.artifact_repository import WORKER_STATES

        source = _GO_STORE.read_text(encoding="utf-8")
        block = re.search(r"var WorkerStates = \[\]string\{(.*?)\}", source, re.S)
        self.assertIsNotNone(block, "admin.WorkerStates is gone; the route can no longer validate")
        self.assertEqual(set(re.findall(r'"([a-z]+)"', block.group(1))), set(WORKER_STATES))

    def test_both_stacks_clamp_the_same_columns_to_the_same_widths(self):
        source = _GO_ROUTE.read_text(encoding="utf-8")
        found = dict(
            (name, int(value))
            for name, value in re.findall(r"(max\w+Runes)\s+=\s+(\d+)", source)
        )
        # The widths migration 0008 gave worker_model_inventory, which is what
        # record_worker_state slices to before it writes.
        self.assertEqual(found.get("maxWorkerIDRunes"), 128)
        self.assertEqual(found.get("maxModelKeyRunes"), 96)
        self.assertEqual(found.get("maxModelVersionRunes"), 64)
        self.assertEqual(found.get("maxWorkerMessageRunes"), 500)

    def test_the_route_upserts_on_the_pair_the_table_constrains(self):
        # A container that restarts, or a Runpod task whose on_start ran twice,
        # must move its own row rather than add one.
        source = _GO_STORE.read_text(encoding="utf-8")
        self.assertIn("on conflict (worker_id, model_key) do update", source)


if __name__ == "__main__":
    unittest.main()
