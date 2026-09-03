"""Where an impersonation reference comes from, and where it no longer comes from.

`face_mode="impersonate"` needs the photo a user uploaded. Resolving it used to
mean importing `backend.storage.file_store` from inside an attack — the one
place the DB-less engine reached into the control plane, and on a Runpod worker a
lookup that could only ever return nothing, so an impersonation job quietly ran
untargeted. The reference now travels as object keys in the job config.

These tests pin both halves: the resolver prefers what the caller supplied, and
the attacks no longer perform the lookup themselves.
"""

import ast
import pathlib
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from engine.attacks import face_reference

_ATTACKS = pathlib.Path(__file__).resolve().parents[1] / "engine" / "attacks"


class ResolverTests(unittest.TestCase):
    def test_supplied_paths_win_and_no_store_is_consulted(self):
        with TemporaryDirectory() as workspace:
            image = pathlib.Path(workspace) / "face.jpg"
            embedding = pathlib.Path(workspace) / "face.pt"
            image.write_bytes(b"jpeg")
            embedding.write_bytes(b"tensor")
            paths = {"image": str(image), "embedding": str(embedding)}

            with patch.object(face_reference, "_from_local_store") as store:
                self.assertEqual(face_reference.image_path("ref-1", paths), str(image))
                self.assertEqual(face_reference.embedding_path("ref-1", paths), embedding)
            store.assert_not_called()

    def test_a_supplied_path_that_is_not_there_is_not_second_guessed(self):
        # The control plane said where it put the file. If it is missing, the
        # download failed — falling back to a local store would only find
        # something on a machine that has one, which is not where this runs.
        paths = {"image": "/nonexistent/face.jpg", "embedding": "/nonexistent/face.pt"}

        with patch.object(face_reference, "_from_local_store") as store:
            self.assertIsNone(face_reference.image_path("ref-1", paths))
            self.assertIsNone(face_reference.embedding_path("ref-1", paths))
        store.assert_not_called()

    def test_the_desktop_path_still_finds_the_embedding_beside_the_image(self):
        with TemporaryDirectory() as workspace:
            image = pathlib.Path(workspace) / "face.jpg"
            image.write_bytes(b"jpeg")
            image.with_suffix(".pt").write_bytes(b"tensor")

            with patch.object(face_reference, "_from_local_store", return_value=image):
                self.assertEqual(face_reference.image_path("ref-1", None), str(image))
                self.assertEqual(
                    face_reference.embedding_path("ref-1", None), image.with_suffix(".pt")
                )

    def test_no_reference_and_no_paths_is_simply_nothing(self):
        self.assertIsNone(face_reference.image_path(None, None))
        self.assertIsNone(face_reference.embedding_path(None, {}))

    def test_an_unreadable_embedding_is_a_missing_one_rather_than_a_crash(self):
        class _Torch:
            @staticmethod
            def load(*_args, **_kwargs):
                raise RuntimeError("truncated file")

        with TemporaryDirectory() as workspace:
            embedding = pathlib.Path(workspace) / "face.pt"
            embedding.write_bytes(b"not a tensor")

            result = face_reference.load_embedding(
                "ref-1", {"embedding": str(embedding)}, "cpu", _Torch
            )

        # The attack falls back to untargeted, which is a weaker result rather
        # than a lost job.
        self.assertIsNone(result)

    def test_the_embedding_is_loaded_without_executing_it(self):
        # It came from a bucket an uploader can write to. A pickle that runs on
        # load is not something a worker should offer them.
        seen = {}

        class _Torch:
            @staticmethod
            def load(path, **kwargs):
                seen.update(kwargs)

                class _Tensor:
                    shape = (1, 512)

                return _Tensor()

        with TemporaryDirectory() as workspace:
            embedding = pathlib.Path(workspace) / "face.pt"
            embedding.write_bytes(b"tensor")
            face_reference.load_embedding("ref-1", {"embedding": str(embedding)}, "cpu", _Torch)

        self.assertTrue(seen.get("weights_only"))


class BoundaryTests(unittest.TestCase):
    """The attacks must not reach into the control plane any more."""

    def _imports(self, name):
        tree = ast.parse((_ATTACKS / name).read_text(encoding="utf-8"))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
            elif isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
        return modules

    def test_no_attack_imports_the_file_store(self):
        for name in ("combined_attack.py", "uap_attack.py"):
            modules = self._imports(name)
            offenders = {module for module in modules if module.startswith("backend")}
            self.assertEqual(
                offenders, set(),
                f"{name} imports {offenders}; a DB-less worker cannot satisfy that",
            )

    def test_the_resolver_is_the_only_place_that_may(self):
        # Kept, and only here, for the desktop build: it runs the pipeline
        # in-process against a local store and has no control plane to have
        # resolved anything.
        source = (_ATTACKS / "face_reference.py").read_text(encoding="utf-8")
        self.assertIn("from backend.storage.file_store import file_store", source)
        self.assertIn("desktop", source.lower())


if __name__ == "__main__":
    unittest.main()
