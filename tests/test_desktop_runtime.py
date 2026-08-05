import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class DesktopRuntimeTests(unittest.TestCase):
    def test_configure_runtime_uses_external_writable_data_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            resource_root = Path(temp_dir) / "resources"
            data_root = Path(temp_dir) / "user-data"
            resource_root.mkdir()

            from desktop.paths import configure_runtime

            with patch.dict(
                os.environ,
                {
                    "ADVERSARIAL_VIDEO_RESOURCE_DIR": str(resource_root),
                    "ADVERSARIAL_VIDEO_DATA_DIR": str(data_root),
                },
                clear=False,
            ):
                paths = configure_runtime()
                self.assertEqual(
                    os.environ["ADVERSARIAL_VIDEO_UPLOAD_DIR"], str(paths.upload_dir)
                )
                self.assertEqual(
                    os.environ["ADVERSARIAL_VIDEO_JOBS_DIR"], str(paths.jobs_dir)
                )

            self.assertEqual(paths.resource_root, resource_root.resolve())
            self.assertEqual(paths.data_root, data_root.resolve())
            self.assertTrue(paths.upload_dir.is_dir())
            self.assertTrue(paths.jobs_dir.is_dir())
            self.assertTrue(paths.logs_dir.is_dir())
            self.assertFalse(paths.data_root.is_relative_to(paths.resource_root))

    def test_frontend_root_prefers_packaged_resource_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            frontend = root / "frontend"
            frontend.mkdir()

            from desktop.paths import frontend_root

            with patch.dict(
                os.environ, {"ADVERSARIAL_VIDEO_RESOURCE_DIR": str(root)}, clear=False
            ):
                self.assertEqual(frontend_root(), frontend.resolve())

    def test_first_run_mode_stores_models_in_writable_user_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            from desktop.paths import configure_runtime

            with patch.dict(
                os.environ,
                {
                    "ADVERSARIAL_VIDEO_RESOURCE_DIR": str(Path(temp_dir) / "resources"),
                    "ADVERSARIAL_VIDEO_DATA_DIR": str(Path(temp_dir) / "data"),
                    "ADVERSARIAL_VIDEO_MODEL_MODE": "first-run",
                },
                clear=False,
            ):
                paths = configure_runtime()
                self.assertEqual(paths.model_root, paths.data_root / "models")
                self.assertEqual(
                    os.environ["ADVERSARIAL_VIDEO_MODEL_DIR"], str(paths.model_root)
                )

    def test_find_free_port_binds_only_to_loopback(self):
        from desktop.server import find_free_port

        class FakeSocket:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def bind(self, address):
                self.address = address

            def getsockname(self):
                return (self.address[0], 43123)

        fake_socket = FakeSocket()
        with patch("desktop.server.socket.socket", return_value=fake_socket):
            port = find_free_port()

        self.assertEqual(fake_socket.address, ("127.0.0.1", 0))
        self.assertEqual(port, 43123)


if __name__ == "__main__":
    unittest.main()
