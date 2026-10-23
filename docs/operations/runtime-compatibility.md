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

- Deploy the web image and the corresponding executor image from the same
  approved commit. RunPod cloud HV2/HV7 uses `gpu-video`; the persistent
  `cpu-video` runner remains a separate CPU path.
- Apply Alembic migration `0013` before upgraded workers publish inventory and
  authenticated RunPod attempt state, then
  restart workers so `worker_class` and fresh capability states are recorded.
- Selected HV2/HV7 processors require the complete ready set on one eligible
  `cpu-video` or `gpu-video` worker from the active release. Inventory expires
  after 300 seconds; persistent video workers refresh it every 60 seconds.
  Local execution checks its own model root instead. Optional validators do not
  block base processing.
- Persistent video inventory readiness requires the local manifest to match the
  active release name and manifest hash, and each capability artifact to match its declared
  size/SHA256. Promotion does not relabel unchanged old-release files as ready.
  Claims require the claiming worker's complete set; post-claim verification
  closes release races. Model caches are invalidated at job boundaries on a
  verified release change, not by a busy heartbeat.
- RunPod uses a Contabo HMAC bridge and a credential scoped to each job. Configure
  `RUNPOD_BRIDGE_URL`/`RUNPOD_BRIDGE_SIGNING_SECRET` only on Contabo; the endpoint
  receives neither a global signing key nor PostgreSQL/R2 credentials.
- Advanced OCR/face/face-ensemble remains fail-closed until a licensed, verified
  release is published on the serverless executor and its release-bound readiness
  is confirmed. Local artifact presence or another worker's ready rows cannot
  qualify that executor. Base processing does not require these optional models.
- `cpu-audio` has an empty module allowlist and must not claim HV7 work.
- Current HV7 requests require an owned, completed MP3 upload plus the closed
  `hv7_lfe_gain_mode` field. Payloads from the retired audio-laboratory draft
  fail closed instead of being interpreted as the new workflow.
- One MP3 can be referenced by every video in a batch. Retention cleanup keeps
  that upload while any job still references it and deletes it after the last
  referencing job expires.
- HV7 runs HV2 protection, visual edits/variations and reprotection, then Hide
  Audio AAC 5.1/LFE on the base and successful variations.

See [Model capability runtime](model-capability-runtime.md) for artifact paths,
state meanings, preflight, operator commands, licensing, and staged validation.
Catalog entries neither install nor license models; frontend state cannot enable
a model, and readiness does not guarantee any external platform outcome.
For the cloud bridge contract and rollout, see
[RunPod Serverless deployment](../deployment/RUNPOD_SERVERLESS.md).
