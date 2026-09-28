"""Versioned and explainable local/cloud routing policy."""


POLICY_VERSION = 2
_PROFILES = {
    "media_tools": {"memory": 2, "disk": 1, "ffmpeg": True},
    "hide_image_1": {"memory": 2, "disk": 1},
    "hide_image_2": {"memory": 2, "disk": 1},
    "hide_video_2": {"memory": 4, "disk": 2, "ffmpeg": True},
    "hide_video_1": {
        "memory": 16, "disk": 8, "accelerators": {"cuda", "mps"},
        "vram": 6, "models": {"yolo:v8n", "clip:vit-b-32"},
    },
    "hide_video_3": {
        "memory": 16, "disk": 8, "accelerators": {"cuda", "mps"},
        "vram": 8, "models": {"yolo:v8n", "clip:vit-b-32"},
    },
    "hide_video_4": {
        "memory": 8, "disk": 4, "accelerators": {"cuda", "mps"},
        "vram": 4, "models": {"whisper:tiny"},
    },
    "hide_video_5": {
        "memory": 16,
        "disk": 8,
        "ffmpeg": True,
        "accelerators": {"cuda", "mps"},
        "vram": 8,
        "models": {"yolo:v8n", "clip:vit-b-32", "nsfw:open-nsfw"},
    },
    "hide_video_6": {
        "memory": 8,
        "disk": 8,
        "ffmpeg": True,
    },
    "hide_video_7": {"memory": 4, "disk": 4, "ffmpeg": True},
}


def recommend_route(module_id, report, requested="auto"):
    if module_id not in _PROFILES:
        raise ValueError("unknown_module")
    if requested not in {"auto", "local", "cloud"}:
        raise ValueError("unknown_execution_route")

    profile = _PROFILES[module_id]
    reasons = []
    local_supported = report.get("client_type") == "desktop"
    if not local_supported:
        reasons.append("O processamento nativo requer o aplicativo HideVideo Desktop.")
    if report.get("memory_class_gib", 0) < profile["memory"]:
        local_supported = False
        reasons.append(f"Memória local abaixo de {profile['memory']} GiB.")
    if report.get("disk_class_gib", 0) < profile["disk"]:
        local_supported = False
        reasons.append(f"Espaço temporário abaixo de {profile['disk']} GiB.")
    if profile.get("ffmpeg") and not report.get("ffmpeg"):
        local_supported = False
        reasons.append("FFmpeg local não está disponível.")
    accelerators = profile.get("accelerators")
    if accelerators and report.get("accelerator") not in accelerators:
        local_supported = False
        reasons.append("Acelerador compatível não foi detectado.")
    if accelerators and report.get("accelerator") != "mps" and report.get("vram_class_gib", 0) < profile.get("vram", 0):
        local_supported = False
        reasons.append(f"VRAM local abaixo de {profile['vram']} GiB.")
    missing_models = profile.get("models", set()) - set(report.get("models", []))
    if missing_models:
        local_supported = False
        reasons.append("Modelos locais necessários ainda não estão instalados.")

    if requested == "cloud":
        selected = "cloud"
        reasons = ["Nuvem selecionada pelo usuário."]
    elif requested == "local":
        selected = "local" if local_supported else "unavailable"
        if local_supported:
            reasons = ["Este computador atende ao perfil seguro do módulo."]
    else:
        selected = "local" if local_supported else "cloud"
        if local_supported:
            reasons = ["Execução local evita upload e atende aos requisitos do módulo."]
        elif not reasons:
            reasons = ["Nuvem escolhida para preservar estabilidade e desempenho."]

    return {
        "policy_version": POLICY_VERSION,
        "requested_route": requested,
        "selected_route": selected,
        "local_supported": local_supported,
        "reasons": reasons,
    }
