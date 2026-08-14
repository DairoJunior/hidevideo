import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class FakeS3Client:
    def __init__(self):
        self.calls = []
        self.objects = {}

    def upload_file(self, filename, bucket, key):
        self.calls.append(("upload_file", filename, bucket, key))
        self.objects[key] = Path(filename).stat().st_size

    def download_file(self, bucket, key, filename):
        self.calls.append(("download_file", bucket, key, filename))
        Path(filename).write_bytes(b"downloaded")

    def head_object(self, Bucket, Key):
        self.calls.append(("head_object", Bucket, Key))
        if Key not in self.objects:
            error = RuntimeError("not found")
            error.response = {"Error": {"Code": "404"}}
            raise error
        return {"ContentLength": self.objects[Key], "ETag": '"etag-123"'}

    def delete_object(self, Bucket, Key):
        self.calls.append(("delete_object", Bucket, Key))
        self.objects.pop(Key, None)


class ObjectStoreTests(unittest.TestCase):
    def setUp(self):
        from backend.storage.object_store import ObjectStore

        self.client = FakeS3Client()
        self.store = ObjectStore(client=self.client, bucket="private-media")

    def test_put_file_streams_with_s3_transfer_api(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "video.mp4"
            source.write_bytes(b"123456")

            with patch.object(Path, "read_bytes", side_effect=AssertionError("must stream")):
                metadata = self.store.put_file("uploads/user/video.mp4", source)

        self.assertEqual(metadata.key, "uploads/user/video.mp4")
        self.assertEqual(metadata.size, 6)
        self.assertEqual(metadata.etag, "etag-123")
        self.assertEqual(self.client.calls[0][0], "upload_file")

    def test_download_file_streams_to_destination(self):
        self.client.objects["results/job/output.mp4"] = 10
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "nested" / "output.mp4"
            with patch.object(Path, "read_bytes", side_effect=AssertionError("must stream")):
                metadata = self.store.download_file("results/job/output.mp4", destination)
            self.assertTrue(destination.exists())

        self.assertEqual(metadata.size, 10)
        self.assertIn("download_file", [call[0] for call in self.client.calls])

    def test_rejects_unsafe_object_keys_before_client_call(self):
        invalid_keys = ("/absolute", "../escape", "safe/../escape", "", "safe//empty")
        for key in invalid_keys:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.store.head(key)
        self.assertEqual(self.client.calls, [])

    def test_head_returns_none_for_missing_object_and_delete_reports_existence(self):
        self.assertIsNone(self.store.head("uploads/missing.mp4"))
        self.client.objects["uploads/present.mp4"] = 4
        self.assertTrue(self.store.delete("uploads/present.mp4"))
        self.assertFalse(self.store.delete("uploads/present.mp4"))


class R2SettingsTests(unittest.TestCase):
    def test_settings_require_complete_credentials_without_exposing_values(self):
        from backend.config import get_r2_settings

        environment = {
            "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
            "R2_BUCKET": "hidevideo-media",
            "R2_ACCESS_KEY_ID": "access-secret-value",
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(ValueError, "R2_SECRET_ACCESS_KEY") as raised:
                get_r2_settings()

        self.assertNotIn("access-secret-value", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
