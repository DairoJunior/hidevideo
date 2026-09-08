"""The worker side of compress, rescale and reference-face.

These three used to run inside the FastAPI request that asked for them. What
is pinned here is what changed in the move and what must not: the compression
still refuses to claim a saving it did not make, the rescale still refuses
dimensions that would become an arbitrary allocation on a worker, and a
failure is still reported to the control plane *before* it is raised — a task
that dies without a verdict leaves a user watching a spinner forever.

The ffmpeg runs themselves are stubbed. What they do is ffmpeg's business; what
this module does with their output is the part that can be wrong.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from engine import media_tasks


class _FakeStore:
    """Stands in for the R2 client. Records what was written and what was read."""

    def __init__(self, downloads=None):
        self.downloads = downloads or {}
        self.put = {}
        self.deleted = []

    def download_file(self, key, destination):
        Path(destination).write_bytes(self.downloads.get(key, b"x" * 4096))

    def put_file(self, key, path):
        self.put[key] = Path(path).read_bytes()

    def delete(self, key):
        self.deleted.append(key)
        return True


class _FakeCallback:
    def __init__(self):
        self.completed_with = None
        self.failed_with = None

    def completed(self, task_id, result):
        self.completed_with = (task_id, result)

    def failed(self, task_id, reason):
        self.failed_with = (task_id, reason)


def _ffmpeg_writing(size):
    """Stub _run_ffmpeg so it produces an output file of a chosen size."""

    def run(arguments, *, what):
        output = Path(arguments[-1])
        output.write_bytes(b"y" * size)

    return run


class CompressTests(unittest.TestCase):
    def setUp(self):
        self.store = _FakeStore()
        self.params = {
            "input_key": "uploads/o/u/original.mp4",
            "output_key": "media/o/u/compressed.mp4",
        }

    def test_a_smaller_reencode_is_uploaded_and_reported(self):
        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "_run_ffmpeg", _ffmpeg_writing(1024)), \
                 patch.object(media_tasks, "get_video_info", return_value={}), \
                 patch.object(media_tasks, "validate_video_facts", return_value={"width": 1920}):
                result = media_tasks.compress(
                    params=self.params, object_store=self.store, workspace=Path(workspace)
                )

        self.assertTrue(result["compressed"])
        self.assertEqual(result["object_key"], "media/o/u/compressed.mp4")
        self.assertEqual(result["byte_size"], 1024)
        # Re-probed rather than carried over: a re-encode moves the bitrate and
        # can move the reported duration, and the pipeline reads these.
        self.assertEqual(result["media_facts"], {"width": 1920})
        self.assertIn("media/o/u/compressed.mp4", self.store.put)

    def test_a_reencode_that_saved_nothing_claims_nothing(self):
        # 4096 in, 8192 out. Python's route deleted its output and left the
        # stored file alone; this reports the same verdict and uploads nothing,
        # so the control plane has nothing to repoint the upload at.
        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "_run_ffmpeg", _ffmpeg_writing(8192)):
                result = media_tasks.compress(
                    params=self.params, object_store=self.store, workspace=Path(workspace)
                )

        self.assertFalse(result["compressed"])
        self.assertEqual(result["saved_mb"], 0)
        self.assertNotIn("object_key", result)
        self.assertEqual(self.store.put, {})

    def test_the_original_is_never_deleted_here(self):
        # The row is the record of what exists, so only the control plane may
        # decide the original is no longer referenced.
        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "_run_ffmpeg", _ffmpeg_writing(1024)), \
                 patch.object(media_tasks, "get_video_info", return_value={}), \
                 patch.object(media_tasks, "validate_video_facts", return_value={}):
                media_tasks.compress(
                    params=self.params, object_store=self.store, workspace=Path(workspace)
                )

        self.assertEqual(self.store.deleted, [])


class RescaleTests(unittest.TestCase):
    def setUp(self):
        self.store = _FakeStore()
        self.params = {
            "input_key": "results/o/j/attempt-0/output.mp4",
            "output_key": "media/o/j/scaled-1280x720.mp4",
            "width": 1280,
            "height": 720,
            "filename": "approved_x_1280x720.mp4",
        }

    def test_the_scale_filter_is_built_from_integers(self):
        seen = {}

        def run(arguments, *, what):
            seen["arguments"] = arguments
            Path(arguments[-1]).write_bytes(b"z" * 512)

        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "_run_ffmpeg", run):
                result = media_tasks.rescale(
                    params=self.params, object_store=self.store, workspace=Path(workspace)
                )

        filter_argument = seen["arguments"][seen["arguments"].index("-vf") + 1]
        self.assertIn("scale=1280:720", filter_argument)
        # Letterboxed rather than stretched: the frame is the size that was
        # asked for and nobody's face is distorted to get there.
        self.assertIn("force_original_aspect_ratio=decrease", filter_argument)
        self.assertIn("pad=1280:720", filter_argument)
        self.assertEqual(result["object_key"], "media/o/j/scaled-1280x720.mp4")

    def test_dimensions_outside_the_bound_are_refused_before_ffmpeg_runs(self):
        # The control plane already checks the WxH pattern. This is the second
        # gate, because a worker that trusts its params trusts whatever wrote
        # the row.
        for width, height in ((0, 720), (-1, 720), (1280, 0), (100000, 720)):
            params = dict(self.params, width=width, height=height)
            with TemporaryDirectory() as workspace:
                with patch.object(media_tasks, "_run_ffmpeg") as run:
                    with self.assertRaises(ValueError):
                        media_tasks.rescale(
                            params=params, object_store=self.store, workspace=Path(workspace)
                        )
                run.assert_not_called()


class VerdictTests(unittest.TestCase):
    """run_media_task is the part the control plane depends on."""

    def _run(self, kind, handler):
        callback = _FakeCallback()
        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "MediaTaskCallback", return_value=callback), \
                 patch.dict(media_tasks.HANDLERS, {kind: handler}, clear=False), \
                 patch.dict("os.environ", {
                     "HIDEVIDEO_API_BASE_URL": "http://control-plane",
                     "HIDEVIDEO_INTERNAL_API_TOKEN": "secret",
                 }):
                try:
                    media_tasks.run_media_task(
                        task_id="task-1", kind=kind, params={}, worker_id="runpod-cpu",
                        object_store=_FakeStore(), workspace=Path(workspace),
                    )
                except Exception as error:  # noqa: BLE001 - the point of the test
                    return callback, error
        return callback, None

    def test_a_verdict_is_reported_on_success(self):
        callback, error = self._run("compress", lambda **_: {"compressed": True})

        self.assertIsNone(error)
        self.assertEqual(callback.completed_with, ("task-1", {"compressed": True}))

    def test_a_failure_is_reported_before_it_is_raised(self):
        # Reporting first is what the user needs: the task stops being queued
        # and says why. Re-raising is what Runpod needs, so a transient fault is
        # retried instead of being recorded as a permanent verdict.
        def boom(**_):
            raise RuntimeError("compress_failed")

        callback, error = self._run("compress", boom)

        self.assertIsInstance(error, RuntimeError)
        self.assertIsNone(callback.completed_with)
        self.assertIsNotNone(callback.failed_with)
        self.assertIn("compress_failed", callback.failed_with[1])

    def test_an_unknown_kind_is_reported_rather_than_left_queued(self):
        callback = _FakeCallback()
        with TemporaryDirectory() as workspace:
            with patch.object(media_tasks, "MediaTaskCallback", return_value=callback), \
                 patch.dict("os.environ", {
                     "HIDEVIDEO_API_BASE_URL": "http://control-plane",
                     "HIDEVIDEO_INTERNAL_API_TOKEN": "secret",
                 }):
                with self.assertRaises(ValueError):
                    media_tasks.run_media_task(
                        task_id="task-2", kind="not_a_kind", params={},
                        worker_id="runpod-cpu", object_store=_FakeStore(),
                        workspace=Path(workspace),
                    )

        self.assertIn("unsupported_media_task", callback.failed_with[1])


class ErrorTextTests(unittest.TestCase):
    def test_ffmpeg_stderr_never_reaches_the_verdict(self):
        # The control plane hands a task's error straight to whoever asked, and
        # ffmpeg's stderr names codecs, filters and paths.
        class _Result:
            returncode = 1
            stderr = "Unknown encoder 'libx264' while opening /srv/secret/path.mp4"

        with patch.object(media_tasks.subprocess, "run", return_value=_Result()), \
             patch.object(media_tasks, "get_ffmpeg", return_value="ffmpeg"):
            with self.assertRaises(RuntimeError) as raised:
                media_tasks._run_ffmpeg(["-i", "in.mp4", "out.mp4"], what="compress")

        self.assertEqual(str(raised.exception), "compress_failed")
        self.assertNotIn("libx264", str(raised.exception))
        self.assertNotIn("/srv/secret", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
