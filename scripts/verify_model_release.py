#!/usr/bin/env python3
"""Download a private R2 model release to a temporary cache and verify it."""

import argparse
import tempfile

from engine.models.artifact_manifest import ModelManifest
from engine.models.artifact_sync import ArtifactSynchronizer
from engine.storage.object_store import ObjectStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="packaging/model_manifest.json")
    args = parser.parse_args()
    manifest = ModelManifest.load(args.manifest)
    with tempfile.TemporaryDirectory(prefix="hidevideo-model-verify-") as directory:
        report = ArtifactSynchronizer(ObjectStore.from_environment()).sync(manifest, directory)
    print(f"release={manifest.release} verified={report.verified}/{len(manifest.artifacts)}")


if __name__ == "__main__":
    main()
