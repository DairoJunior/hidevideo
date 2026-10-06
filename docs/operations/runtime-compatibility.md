# Runtime compatibility matrix

The combinations below are reviewed as a unit. Do not update one component in
isolation.

| Target | Python | Torch | Torchvision | Accelerator |
| --- | --- | --- | --- | --- |
| macOS Apple Silicon | 3.12 | 2.13.0 | 0.28.0 | MPS |
| Linux/Windows CPU | 3.12 | 2.13.0 | 0.28.0 | CPU wheel |
| Linux NVIDIA worker | 3.12 | 2.13.0 | 0.28.0 | CUDA 13.2 wheel |

## Evidence

- The official PyTorch wheel indexes publish Torch 2.13.0 and Torchvision
  0.28.0 for Python 3.12 on the targets above.
- `pip-audit` reported no known vulnerabilities for this pair on 2026-08-15.
- The focused HideVideo suite passed on macOS with the new wheels loaded from
  an isolated directory and the existing pinned NumPy/SciPy/Numba stack.

The NVIDIA driver must support CUDA 13.2 before a Linux GPU worker is promoted.
If it does not, select another officially published Torch 2.13 wheel and repeat
the audit and real-media acceptance suite. Never silently fall back to the
vulnerable Torch 2.8 environment.

## HV7 rollout contract

- Deploy the web image and the `cpu-video` worker image from the same commit.
- HV7 belongs to `cpu-video`; `cpu-audio` has an empty module allowlist and
  must not claim HV7 work.
- Current HV7 requests require an owned, completed MP3 upload plus the closed
  `hv7_lfe_gain_mode` field. Payloads from the retired audio-laboratory draft
  fail closed instead of being interpreted as the new workflow.
- One MP3 can be referenced by every video in a batch. Retention cleanup keeps
  that upload while any job still references it and deletes it after the last
  referencing job expires.
