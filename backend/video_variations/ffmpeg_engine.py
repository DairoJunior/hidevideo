"""FFmpeg-backed visual edit intermediates for HV2 variations."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess

from backend.core.ffmpeg_path import get_ffmpeg, get_ffprobe
from backend.core.ffmpeg_encoder import (
    encoder_metadata,
    gpu_acceleration_enabled,
    select_video_encoder,
    video_encoder_options,
)


@dataclass(frozen=True)
class MediaProbe:
    width: int
    height: int
    fps: float
    duration: float
    has_audio: bool


class VariationRenderError(RuntimeError):
    """Stable public failure code plus diagnostics reserved for administrators."""

    def __init__(self, code: str, admin_detail: str = ""):
        super().__init__(code)
        self.code = code
        self.admin_detail = admin_detail


def _even(graph: str) -> str:
    return f"{graph},scale=trunc(iw/2)*2:trunc(ih/2)*2"


def _sutil_clean_graph(probe: MediaProbe, seed: int) -> str:
    return _even("hflip,pad=iw+6:ih+6:3:3:black,eq=brightness=0.10:saturation=0.95,unsharp=5:5:0.5:5:5:0.0,gblur=sigma=0.4,setpts=PTS/1.1")


def _warm_crop_graph(probe: MediaProbe, seed: int) -> str:
    return _even("crop=iw*0.97:ih*0.97,scale=iw/0.97:ih/0.97,colorbalance=rs=.08:gs=.03:bs=-.05,eq=contrast=1.08:saturation=1.12,vignette=PI/4,setpts=PTS/0.9")


def _cool_cinematic_graph(probe: MediaProbe, seed: int) -> str:
    return _even(f"crop=iw*0.98:ih*0.98,scale=iw/0.98:ih/0.98,colorbalance=rs=-.05:bs=.08,noise=alls=8:allf=t+u:all_seed={seed},eq=contrast=1.10,pad=iw:ih+60:0:30:black,setpts=PTS/1.1")


def _vibrant_boost_graph(probe: MediaProbe, seed: int) -> str:
    return _even("eq=saturation=1.20:brightness=0.05,curves=all='0/0.04 1/1',unsharp=5:5:0.8:5:5:0.0,rotate=0.5*PI/180:fillcolor=black,setpts=PTS/0.9")


def _muted_fade_graph(probe: MediaProbe, seed: int) -> str:
    fade_out = max(0.0, probe.duration - 0.5)
    return _even(f"eq=saturation=0.85,fade=t=in:st=0:d=0.5,fade=t=out:st={fade_out:.3f}:d=0.5,scale=iw*0.97:ih*0.97,pad=iw/0.97:ih/0.97:(ow-iw)/2:(oh-ih)/2:black,gblur=sigma=0.35,setpts=PTS/1.1")


def _zoom_quente_graph(probe: MediaProbe, seed: int) -> str:
    return _even("crop=iw*0.97:ih*0.97,scale=iw/0.97:ih/0.97,colorbalance=rs=.12:gs=.06:bs=-.08,curves=all='0/0.04 1/1',unsharp=3:3:0.4,setpts=PTS/1.1")


def _cinza_suave_graph(probe: MediaProbe, seed: int) -> str:
    return _even(f"eq=saturation=0.75:contrast=1.15,vignette=PI/3,noise=alls=18:allf=t+u:all_seed={seed},pad=iw+8:ih+8:4:4:white,setpts=PTS/0.9")


def _reframe_lateral_graph(probe: MediaProbe, seed: int) -> str:
    return _even("split=2[base][front];[base]gblur=sigma=14[soft];[soft][front]overlay=x=main_w*0.04:y=0,eq=saturation=1.08:brightness=0.02,setpts=PTS/1.1")


def _sepia_leve_graph(probe: MediaProbe, seed: int) -> str:
    return _even("hue=h=10:s=0.8,eq=saturation=0.90:brightness=0.08,colorbalance=rs=.10:gs=.05:bs=-.08,pad=iw+6:ih+6:3:3:0xC9A84C,fade=t=in:st=0:d=0.3,setpts=PTS/0.9")


def _neon_pop_graph(probe: MediaProbe, seed: int) -> str:
    return _even("eq=saturation=1.35:contrast=1.12:brightness=-0.05,curves=all='0/0 0.7/0.85 1/1',unsharp=5:5:1.0,setpts=PTS/1.1")


def _foco_central_graph(probe: MediaProbe, seed: int) -> str:
    return _even("crop=iw*0.98:ih*0.98,scale=iw/0.98:ih/0.98,gblur=sigma=0.45,eq=brightness=0.05:saturation=0.92,curves=all='0/0 0.25/0.15 1/1',setpts=PTS/0.9")


def _gelo_graph(probe: MediaProbe, seed: int) -> str:
    return _even(f"hue=h=-15:s=0.85,eq=brightness=0.12:contrast=0.95,noise=alls=6:allf=t+u:all_seed={seed},vignette=PI/5,setpts=PTS/1.1")


def _dark_moody_graph(probe: MediaProbe, seed: int) -> str:
    return _even("eq=brightness=-0.15:contrast=1.18:saturation=1.08,curves=all='0/0 0.35/0.18 1/0.92',vignette=PI/2.5,setpts=PTS/0.9")


def _retro_vhs_graph(probe: MediaProbe, seed: int) -> str:
    return _even(f"hue=h=5:s=1.20,eq=brightness=0.05,noise=alls=28:allf=t+u:all_seed={seed},pad=iw+16:ih+16:8:8:black,setpts=PTS/1.1")


def _limpo_pro_graph(probe: MediaProbe, seed: int) -> str:
    return _even("crop=iw*0.985:ih*0.985,scale=iw/0.985:ih/0.985,hqdn3d=1.5:1.5:6:6,unsharp=5:5:1.2:5:5:0.0,eq=brightness=0.03:contrast=1.05,setpts=PTS/1.1")


def _blur_entrada_graph(probe: MediaProbe, seed: int) -> str:
    intro_sigma = 32 if probe.height >= probe.width else 24
    return _even(f"gblur=sigma=8,gblur=sigma={intro_sigma}:enable='lte(t,5)',eq=contrast=1.02")


GRAPH_BUILDERS = {
    "sutil_clean": _sutil_clean_graph,
    "warm_crop": _warm_crop_graph,
    "cool_cinematic": _cool_cinematic_graph,
    "vibrant_boost": _vibrant_boost_graph,
    "muted_fade": _muted_fade_graph,
    "zoom_quente": _zoom_quente_graph,
    "cinza_suave": _cinza_suave_graph,
    "reframe_lateral": _reframe_lateral_graph,
    "sepia_leve": _sepia_leve_graph,
    "neon_pop": _neon_pop_graph,
    "foco_central": _foco_central_graph,
    "gelo": _gelo_graph,
    "dark_moody": _dark_moody_graph,
    "retro_vhs": _retro_vhs_graph,
    "limpo_pro": _limpo_pro_graph,
    "blur_entrada": _blur_entrada_graph,
}

_TEMPO_PROFILES = {"sutil_clean", "cool_cinematic", "muted_fade", "zoom_quente", "reframe_lateral", "neon_pop", "gelo", "retro_vhs", "limpo_pro"}
_VIDEO_ONLY_SLOW_PROFILES = {"warm_crop", "vibrant_boost", "cinza_suave", "sepia_leve", "foco_central", "dark_moody"}


def build_edit_command(profile_id: str, source: Path, destination: Path, probe: MediaProbe, seed: int) -> list:
    # The manifest intentionally uses 63-bit seeds. FFmpeg's noise filter
    # accepts a signed 32-bit seed only, so keep determinism while crossing
    # that narrower command-line boundary.
    ffmpeg_seed = int(seed) % 2_147_483_647
    try:
        video_graph = GRAPH_BUILDERS[profile_id](probe, ffmpeg_seed)
    except KeyError as exc:
        raise VariationRenderError("unknown_variation_profile", profile_id) from exc

    graph = f"[0:v]{video_graph}[v]"
    audio_map = []
    if probe.has_audio and profile_id in _TEMPO_PROFILES:
        graph += ";[0:a]atempo=1.1[a]"
        audio_map = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    elif probe.has_audio and profile_id in _VIDEO_ONLY_SLOW_PROFILES:
        graph += ";[0:a]atempo=0.9[a]"
        audio_map = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    elif probe.has_audio:
        audio_map = ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k"]

    return [
        get_ffmpeg(), "-v", "error", "-i", str(source),
        "-filter_complex", graph, "-map", "[v]", *audio_map,
        *video_encoder_options(
            select_video_encoder(gpu_enabled=gpu_acceleration_enabled()), cpu_preset="slow",
        ),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-y",
        str(destination),
    ]


def probe_media(path: Path) -> MediaProbe:
    ffprobe = get_ffprobe()
    if not ffprobe:
        return _probe_media_with_ffmpeg(path)
    command = [
        ffprobe, "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VariationRenderError("media_probe_failed", str(exc)) from exc
    if result.returncode != 0:
        raise VariationRenderError("media_probe_failed", result.stderr[-2000:])
    try:
        payload = json.loads(result.stdout)
        video = next(stream for stream in payload["streams"] if stream.get("codec_type") == "video")
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        numerator, denominator = rate.split("/", 1)
        fps = float(numerator) / float(denominator or 1)
        duration = float(video.get("duration") or payload.get("format", {}).get("duration") or 0)
        has_audio = any(stream.get("codec_type") == "audio" for stream in payload["streams"])
        return MediaProbe(int(video["width"]), int(video["height"]), fps, duration, has_audio)
    except (KeyError, StopIteration, TypeError, ValueError, ZeroDivisionError) as exc:
        raise VariationRenderError("media_probe_failed", "invalid ffprobe response") from exc


def _probe_media_with_ffmpeg(path: Path) -> MediaProbe:
    """Read the fields needed by variations when bundled FFmpeg has no ffprobe."""
    command = [
        get_ffmpeg(), "-hide_banner", "-i", str(path),
        "-map", "0", "-f", "null", "-",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VariationRenderError("media_probe_failed", str(exc)) from exc
    report = result.stderr
    if result.returncode != 0 and "Input #" not in report:
        raise VariationRenderError("media_probe_failed", report[-2000:])

    input_report = report.split("Stream mapping:", 1)[0]
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", input_report)
    video_match = re.search(r"Stream #\d+:\d+[^\n]*:\s*Video:[^\n]*", input_report)
    if not duration_match or not video_match:
        raise VariationRenderError("media_probe_failed", "invalid ffmpeg probe response")

    hours, minutes, seconds = duration_match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    video_line = video_match.group(0)
    dimensions = re.search(r",\s*(\d+)x(\d+)(?:\s|\[|,)", video_line)
    frame_rate = re.search(r",\s*(\d+(?:\.\d+)?)\s+fps(?:,|\s)", video_line)
    if not dimensions or not frame_rate:
        raise VariationRenderError("media_probe_failed", "incomplete ffmpeg probe response")

    return MediaProbe(
        width=int(dimensions.group(1)),
        height=int(dimensions.group(2)),
        fps=float(frame_rate.group(1)),
        duration=duration,
        has_audio=bool(re.search(r"Stream #\d+:\d+[^\n]*:\s*Audio:", input_report)),
    )


def render_edit_intermediate(profile_id: str, source: Path, destination: Path, seed: int, timeout_seconds: int) -> dict:
    probe = probe_media(source)
    if profile_id == "capa_estatica":
        from .static_cover import render_static_cover_intermediate

        cover_plan = render_static_cover_intermediate(source, destination, probe, seed, timeout_seconds)
        video_encoder = select_video_encoder(gpu_enabled=gpu_acceleration_enabled())
        command_summary = f"profile={profile_id}; duration={cover_plan.duration_seconds}s"
    else:
        command = build_edit_command(profile_id, source, destination, probe, seed)
        video_encoder = command[command.index("-c:v") + 1]
        timeout = min(max(30, int(probe.duration * 10 + 30)), timeout_seconds)
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, shell=False)
        except subprocess.TimeoutExpired as exc:
            raise VariationRenderError("variation_render_timeout", str(exc)) from exc
        except OSError as exc:
            raise VariationRenderError("variation_render_failed", str(exc)) from exc
        if result.returncode != 0:
            raise VariationRenderError("variation_render_failed", result.stderr[-4000:])
        command_summary = f"profile={profile_id}; audio={probe.has_audio}; duration={probe.duration:.3f}s"
    if not destination.is_file() or destination.stat().st_size <= 0:
        raise VariationRenderError("variation_output_missing", profile_id)

    output_probe = probe_media(destination)
    if output_probe.width % 2 or output_probe.height % 2 or output_probe.duration <= 0:
        raise VariationRenderError("variation_output_invalid", repr(output_probe))
    return {
        "output_path": str(destination),
        "byte_size": destination.stat().st_size,
        "probe": output_probe,
        "command_summary": command_summary,
        **encoder_metadata(video_encoder, gpu_enabled=gpu_acceleration_enabled()),
    }
