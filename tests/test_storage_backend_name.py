import unittest
from unittest.mock import patch


class StorageBackendNameTests(unittest.TestCase):
    def test_local_s3_backend_is_preserved_for_catalog_records(self):
        from backend.config import get_object_storage_backend

        with patch.dict("os.environ", {"OBJECT_STORAGE_BACKEND": "s3-local"}, clear=False):
            self.assertEqual(get_object_storage_backend(), "s3-local")

    def test_production_r2_remains_the_default(self):
        from backend.config import get_object_storage_backend

        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(get_object_storage_backend(), "r2")

    def test_unknown_backend_is_rejected_without_echoing_value(self):
        from backend.config import get_object_storage_backend

        with patch.dict("os.environ", {"OBJECT_STORAGE_BACKEND": "secret-invalid"}, clear=True):
            with self.assertRaises(ValueError) as raised:
                get_object_storage_backend()
        self.assertNotIn("secret-invalid", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
