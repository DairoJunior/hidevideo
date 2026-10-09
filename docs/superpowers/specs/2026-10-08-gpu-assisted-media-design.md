# GPU-assisted HV2/HV7 design

## Goal

Use the Contabo VPS and a real GPU worker together: the VPS remains the control plane (API, queue, PostgreSQL, shared object storage and result delivery), while a GPU-capable worker claims HV2/HV7 jobs and accelerates the visual/video encode when its FFmpeg build exposes NVIDIA NVENC. The system must remain correct when no GPU worker is connected or when NVENC is unavailable.

## Requirements

1. Keep `cpu-video` as a safe fallback for `hide_video_2`, `hide_video_6`, `hide_video_7` and `media_tools`.
2. Add a separate capability-scoped `gpu-video` worker class for `hide_video_2` and `hide_video_7`. It must require a GPU and must not claim model-lab modules.
3. GPU acceleration is opt-in by worker capability, not by an arbitrary utilization percentage. A GPU worker processes one leased job at a time, allowing the GPU to run at full available capacity without oversubscribing memory.
4. Select `h264_nvenc` only when it is actually available and the worker is GPU-enabled. Otherwise use the existing `libx264` path with no functional change.
5. HV7's final audio mux remains lossless with respect to the video stream (`-c:v copy`); the GPU optimization applies to the HV2 visual/base encode and variation renders that precede the final mux.
6. Every result must report the selected worker class and the actual video encoder (`h264_nvenc` or `libx264`) so operators can verify whether acceleration happened.
7. No new third-party Python dependency may be required. Existing FFmpeg and CUDA/NVIDIA runtime availability remain deployment prerequisites for GPU workers.
8. The VPS must never be treated as a GPU worker merely because a GPU endpoint exists elsewhere. A RunPod/other GPU worker must be separately deployed with shared database/object-storage access and `WORKER_CLASS=gpu-video`.

## Non-goals

- No arbitrary GPU percentage throttle.
- No destructive migration of existing CPU workers.
- No automatic creation or billing changes in RunPod/Contabo from application code.
