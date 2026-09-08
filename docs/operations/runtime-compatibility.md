# Runtime compatibility matrix

The combinations below are reviewed as a unit. Do not update one component in
isolation.

| Target | Runtime | Key pins | Accelerator |
| --- | --- | --- | --- |
| macOS Apple Silicon (dev) | Python 3.12 | torch 2.13.0, torchvision 0.28.0 | MPS, smoke-tested |
| Linux/Windows CPU (dev, `Dockerfile`, CI) | Python 3.12 | torch 2.13.0, torchvision 0.28.0 | CPU wheel |
| Beam `hidevideo-cpu` | Python not pinned | numpy 2.0.2, opencv-python-headless 4.13.0.92, pillow 12.3.0, scipy 1.13.1 | none |
| Beam `hidevideo-cuda` | Python not pinned | torch 2.13.0, torchvision 0.28.0, ultralytics 8.4.14, numpy 2.0.2, opencv-python-headless 4.13.0.92, pillow 12.3.0, scipy 1.13.1 | RTX 4090 ×1 |
| Beam `hidevideo-whisper` | Python not pinned | torch 2.13.0, openai-whisper 20250625, numpy 2.0.2, opencv-python-headless 4.13.0.92 | RTX 4090 ×1 |
| Go control plane | Go 1.25.0 | `golang:1.25-alpine` build, `gcr.io/distroless/static-debian12:nonroot` runtime, `CGO_ENABLED=0` | none |
| `webapp/` SPA | Node 22 | next 16.3.2, react 19.1.1, react-dom 19.1.1, typescript 5.7.2 | none |

## The three Beam pools

Each pool's image is declared inline in `engine/beam_app.py` as
`Image(python_packages=[...])`, and that declaration — not
`requirements.txt` — is what ships in a deployed worker.
`engine/requirements-beam.txt` pins only `beam-client==0.2.207`, the CLI used
to run `beam deploy`; it is a dev-machine convenience and says nothing about
container contents.

The lists differ on purpose. `hidevideo-cpu` carries no Torch at all, and
pulling CUDA wheels into it would cost minutes of cold start. Note that this is
a claim about the *image*, not about the modules: two of the four it serves are
model-backed — `packaging/model_manifest.json` assigns YOLO, CLIP and
torchvision weights to `hide_image_1` and torchvision weights to
`hide_image_2` — so if that pool is ever asked to run them under Torch rather
than through the ONNX/OpenCV paths, this row is what has to change first. `hidevideo-whisper` carries Torch but not torchvision, pillow or
scipy: it runs `hide_video_4` and needs the Whisper weights only.
`hidevideo-cuda` is the one image with the full CV stack, for `hide_video_1`
and `hide_video_3`.

**The worker Python version is not pinned.** None of the three `Image(...)`
declarations sets `python_version`, so the interpreter is whatever the Beam
base image provides, and nothing in this repository asserts it is 3.12. The
3.12 in the first two rows comes from `Dockerfile` (`python:3.12-slim`) and
from `.github/workflows/ci.yml`; neither applies to a Beam container. Treat the
worker interpreter as an untracked variable until `python_version` is set
explicitly, and re-read that assumption before blaming a wheel for a
worker-only failure.

There is no driver row any more. The images request `gpu="RTX4090"` and a list
of pip packages; they install no CUDA toolkit and no kernel module. Beam
supplies the GPU host and its driver, so there is no operator-side driver
version to check before a GPU pool is promoted, and no self-managed Linux GPU
host left to check it on. What is left to verify is that the Torch wheel pip
resolves inside the image actually finds the GPU — a `torch.cuda.is_available()`
that returns false degrades silently to CPU via `engine/core/device.py`, which
on a 1800s pipeline timeout reads as a hang rather than a misconfiguration.

## Evidence, and what it does not cover

The official PyTorch wheel indexes publish Torch 2.13.0 and Torchvision 0.28.0
for Python 3.12 on macOS arm64 and Linux. The focused HideVideo suite passed on
macOS with those wheels and the existing pinned NumPy/SciPy/Numba stack.

The `pip-audit` line this document used to carry was hand-dated 2026-08-15 and
is stale. The audit now runs in CI (`dependency-audit` in
`.github/workflows/ci.yml`, `pip-audit==2.9.0` via
`scripts/audit_dependencies.sh`), which is the number to trust — but read its
scope before trusting it further than it goes:

- It audits `requirements.txt` and nothing else. The Beam image lists are not
  an input to it. Every package named in those three images does currently
  appear in `requirements.txt` at the same version, so they are covered by
  coincidence rather than by construction: change a pin in `beam_app.py` alone
  and no job in this repository will look at it.
- It runs with `--no-deps`, so only the pinned direct set is examined. The Beam
  images resolve their own transitive closure from a much smaller root set than
  `requirements.txt` does, and that closure is never audited.
- `beam-client==0.2.207` is audited by nothing.
- The CLIP VCS line is stripped before the audit, since `pip-audit` cannot
  resolve it; it is protected instead by the full-SHA contract in
  `tests/test_dependency_contract.py`.

So a Beam-only pin change is the case this matrix exists to catch, because
automation will not. Any such change goes through a review of the whole row,
plus the real-media acceptance suite on the affected pool. Never silently fall
back to the vulnerable Torch 2.8 environment.
