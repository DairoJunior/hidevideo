import unittest

from backend.storage.object_store import ObjectStore


class _Client:
    def __init__(self):
        self.calls = []
        self.size = 33

    def create_multipart_upload(self, **kwargs):
        self.calls.append(("create", kwargs))
        return {"UploadId": "upload-123"}

    def generate_presigned_url(self, operation, **kwargs):
        self.calls.append(("presign", operation, kwargs))
        return "https://r2.example/object?X-Amz-Signature=redacted"

    def complete_multipart_upload(self, **kwargs):
        self.calls.append(("complete", kwargs))
        return {"ETag": '"complete-etag"'}

    def abort_multipart_upload(self, **kwargs):
        self.calls.append(("abort", kwargs))

    def list_parts(self, **kwargs):
        self.calls.append(("list", kwargs))
        return {
            "Parts": [
                {"PartNumber": 2, "ETag": '"etag-2"', "Size": 10},
                {"PartNumber": 1, "ETag": '"etag-1"', "Size": 23},
            ],
            "IsTruncated": False,
        }

    def head_object(self, **kwargs):
        self.calls.append(("head", kwargs))
        return {"ContentLength": self.size, "ETag": '"complete-etag"'}


class MultipartObjectStoreTests(unittest.TestCase):
    def setUp(self):
        self.client = _Client()
        self.store = ObjectStore(self.client, "private-media")
        self.key = "uploads/user/upload/original.mp4"

    def test_create_and_presign_are_scoped_to_one_private_part(self):
        upload_id = self.store.create_multipart(self.key, "video/mp4")
        url = self.store.presign_upload_part(self.key, upload_id, 7, 1800)

        self.assertEqual(upload_id, "upload-123")
        self.assertTrue(url.startswith("https://r2.example/"))
        operation, params = self.client.calls[1][1:]
        self.assertEqual(operation, "upload_part")
        self.assertEqual(params["ExpiresIn"], 1800)
        self.assertEqual(params["Params"], {
            "Bucket": "private-media",
            "Key": self.key,
            "UploadId": "upload-123",
            "PartNumber": 7,
        })

    def test_completion_sorts_parts_and_returns_verified_metadata(self):
        metadata = self.store.complete_multipart(self.key, "upload-123", [
            {"part_number": 2, "etag": '"etag-2"'},
            {"part_number": 1, "etag": "etag-1"},
        ])

        submitted = self.client.calls[0][1]["MultipartUpload"]["Parts"]
        self.assertEqual(submitted, [
            {"PartNumber": 1, "ETag": "etag-1"},
            {"PartNumber": 2, "ETag": "etag-2"},
        ])
        self.assertEqual(metadata.size, 33)
        self.assertEqual(metadata.etag, "complete-etag")

    def test_list_normalizes_etags_and_abort_is_private(self):
        parts = self.store.list_uploaded_parts(self.key, "upload-123")
        self.store.abort_multipart(self.key, "upload-123")

        self.assertEqual(parts, [
            {"part_number": 1, "etag": "etag-1", "size": 23},
            {"part_number": 2, "etag": "etag-2", "size": 10},
        ])
        self.assertEqual(self.client.calls[-1][0], "abort")

    def test_invalid_part_numbers_and_duplicate_completion_parts_fail_before_network(self):
        for part_number in (0, 10001):
            with self.subTest(part_number=part_number), self.assertRaises(ValueError):
                self.store.presign_upload_part(self.key, "upload-123", part_number, 1800)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.store.complete_multipart(self.key, "upload-123", [
                {"part_number": 1, "etag": "a"},
                {"part_number": 1, "etag": "b"},
            ])
        self.assertEqual(self.client.calls, [])


if __name__ == "__main__":
    unittest.main()
