"""Regenera o catálogo de modelos a partir do manifesto e do código atual."""

from __future__ import annotations

import json
from pathlib import Path

from pdf_theme import (
    AMBER, BLUE, CYAN, GREEN, RED, BODY, H1, H2, SMALL,
    build_pdf, bullet, callout, cover, data_table, para, rule, section_break,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "packaging/model_manifest.json"
OUTPUT = ROOT / "docs/Modelos_IA_Explicados.pdf"


def mb(value: int) -> str:
    return f"{value / 1_000_000:.1f} MB"


def build() -> Path:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    artifacts = manifest["models"]
    total = sum(item["size_bytes"] for item in artifacts)
    story: list = []

    cover(
        story,
        "Modelos e artefatos de IA",
        "Inventário verificável, uso por módulo, requisitos de hardware e operação distribuída",
        "2026.09",
    )
    story.append(para(
        "Este documento substitui o catálogo antigo de sete modelos. A versão atual usa "
        f"<b>{len(artifacts)} artefatos versionados</b>, totalizando <b>{total / 1_000_000_000:.2f} GB</b>. "
        "Os arquivos são declarados no manifesto de release, verificados por tamanho e SHA-256 e "
        "carregados somente pelos módulos que realmente precisam deles."
    ))
    story.append(callout(
        "Como interpretar o catálogo",
        "Artefato é o arquivo de pesos ou definição. Modelo é a arquitetura que o consome. "
        "HV6 e Ferramentas de Mídia são CPU-only. HV2/HV7 não dependem desses pesos para "
        "transformar mídia, mas podem acelerar opcionalmente o encode visual com gpu-video.", CYAN,
    ))
    story.append(para("Resumo executivo", H1))
    story.append(data_table(
        ["Família", "Artefatos", "Função", "Execução preferida"],
        [
            ["Whisper", "tiny, base, small", "Laboratório ASR do HV4", "GPU/MPS; tiny é o menor"],
            ["CLIP", "ViT-B/32, RN50", "Semântica e embeddings visuais", "Worker GPU model-lab"],
            ["YOLOv8", "n, s, m", "Objetos e gradientes visuais", "Worker GPU model-lab"],
            ["Torchvision", "ResNet50, EfficientNet-B0, ViT-B/16, DenseNet121", "Ensemble e transferibilidade", "Worker GPU model-lab"],
            ["ResNet18", "checkpoint ImageNet", "Base leve para OCR/classificação auxiliar", "GPU ou CPU conforme fluxo"],
            ["OpenNSFW", "prototxt + Caffe weights", "Triagem defensiva anterior ao HV5", "Worker GPU model-lab"],
            ["InsightFace", "AntelopeV2: SCRFD + GlintR100", "Validação facial independente após HV2/HV7", "ONNX Runtime CPU/GPU"],
        ], [2.4, 3.8, 5.2, 4.3],
    ))
    story.append(para(
        "Nota: Face no HV6 usa detecção OpenCV e transformação NumPy/OpenCV. O documento antigo "
        "descrevia ArcFace, CosFace e AdaFace como pesos obrigatórios do release atual; eles não "
        "constam no manifesto 2026.10.12.1 e não devem ser tratados como dependência do processador. "
        "O AntelopeV2 agora é implantado separadamente apenas como validador independente.", SMALL,
    ))

    story.append(section_break())
    story.append(para("1. Inventário do release", H1))
    story.append(para(
        f"Release <b>{manifest['release']}</b>, schema {manifest['schema_version']}. "
        "A coluna Módulos reflete o manifesto atual; não é uma promessa de eficácia fora desses fluxos."
    ))
    rows = [[item["id"], mb(item["size_bytes"]), ", ".join(item["modules"]), item["sha256"][:12] + "..."] for item in artifacts]
    story.append(data_table(["Artefato", "Tamanho", "Módulos declarados", "SHA-256"], rows, [4.5, 2.0, 5.9, 3.3]))

    story.append(section_break())
    story.append(para("2. Famílias de modelos", H1))
    families = [
        ("YOLOv8 n/s/m", "Detectores de objetos", "O modelo n é o padrão e o mais leve. As variantes s e m ampliam capacidade e custo. O sistema acessa o módulo interno com gradientes para HV1/HV5 e pode usá-las em ensembles.", "6.5 MB, 22.6 MB e 52.1 MB", BLUE),
        ("CLIP ViT-B/32 e RN50", "Semântica imagem-texto", "Produzem embeddings visuais comparáveis com textos. ViT-B/32 é o padrão; RN50 é alternativa de ensemble. São pesos grandes e devem ficar no worker model-lab.", "353.9 MB e 255.8 MB", RED),
        ("Torchvision ensemble", "Diversidade de arquiteturas", "ResNet50, EfficientNet-B0, ViT-B/16 e DenseNet121 fornecem objetivos adicionais para diversidade experimental e transferibilidade.", "21.4 MB a 346.3 MB", AMBER),
        ("Whisper tiny/base/small", "Reconhecimento automático de fala", "Usados pelo laboratório HV4 para comparar áudio de referência e perturbação direcionada. O modelo escolhido altera memória, latência e precisão.", "75.6 MB, 145.3 MB e 483.6 MB", CYAN),
        ("ResNet18", "Backbone auxiliar", "Checkpoint versionado para fluxos de OCR/classificação associados a HV3 e Hide Image 2. O arquivo fica no cache Torch compartilhado.", "46.8 MB", GREEN),
        ("OpenNSFW Caffe", "Triagem defensiva", "O HV5 amostra até 12 frames antes da transformação. Resultado acima do limiar bloqueia o job; o módulo não usa esse classificador para suprimir moderação.", "23.9 MB + definição", GREEN),
    ]
    for title, role, detail, size, color in families:
        story.append(para(title, H2))
        story.append(para(f"<b>Papel:</b> {role}. <b>Arquivos:</b> {size}."))
        story.append(callout("Como o sistema usa", detail, color))

    story.append(section_break())
    story.append(para("3. Módulos e dependências reais", H1))
    story.append(data_table(
        ["Módulo", "Modelos / motor", "Worker", "Observação operacional"],
        [
            ["HV1", "YOLO + CLIP; ensemble opcional", "model-lab", "Ataque por gradientes; maior custo visual"],
            ["HV2", "NumPy/OpenCV; DCT opcional", "cpu-video / gpu-video", "Sem pesos; GPU opcional no encode de vídeo"],
            ["HV3", "OCR/ResNet18 + áudio", "model-lab", "Contrato atual exige modelos e aceleração"],
            ["HV4", "Whisper tiny/base/small", "model-lab", "Laboratório ASR local, sem promessa externa"],
            ["HV5", "YOLO + CLIP + ResNet50 + OpenNSFW", "model-lab", "Triagem, streaming, LSB e compressão"],
            ["HV6", "OpenCV + NumPy", "cpu-video", "CPU-only; face tracking e cobertura"],
            ["HV7", "Base HV2 + DSP + FFmpeg", "gpu-video / cpu-video", "GPU opcional na base visual; mux final copia vídeo e gera AAC 5.1"],
            ["Hide Image 1/2", "Modelos visuais conforme modo", "model-lab", "Processamento de imagem única"],
            ["Media Tools", "OpenCV + FFmpeg", "cpu-video", "Sem modelos; metadados e ruído"],
        ], [2.3, 4.8, 3.1, 5.5],
    ))

    story.append(section_break())
    story.append(para("4. Cache, verificação e prontidão", H1))
    for text in [
        "O manifesto define id, versão, origem, destino, chave R2, tamanho e SHA-256 de cada artefato.",
        "Workers model-lab sincronizam e verificam pesos antes de aceitar jobs; falha de integridade bloqueia a prontidão.",
        "MODEL_OFFLINE_REQUIRED=1 impede download silencioso durante a execução web.",
        "ADVERSARIAL_VIDEO_MODEL_DIR, TORCH_HOME e caches devem apontar para armazenamento persistente da instância GPU.",
        "Workers CPU não devem carregar Torch, CLIP ou Whisper para HV2, HV6, HV7 e Ferramentas de Mídia.",
    ]:
        story.append(bullet(text))
    story.append(callout(
        "Regra de implantação",
        "Web e workers compartilham PostgreSQL/Supabase e R2, mas não compartilham memória nem disco temporário. "
        "O R2 transporta uploads, resultados e releases; o banco coordena estado, leases e capabilities.", BLUE,
    ))
    story.append(para("5. Hardware e dimensionamento", H1))
    story.append(data_table(
        ["Classe", "Módulos", "Mínimo lógico", "Recomendação"],
        [
            ["cpu-video", "HV2, HV6, HV7, Media Tools", "4-8 GiB RAM, FFmpeg", "Fallback CPU mantido na Contabo"],
            ["gpu-video", "Somente HV2 e HV7", "NVIDIA/CUDA e FFmpeg NVENC", "Aceleração opcional do encode; não executa model-lab"],
            ["model-lab", "HV1, HV3, HV4, HV5, imagens", "CUDA, 8-16 GiB RAM, 4-8 GiB VRAM", "GPU NVIDIA e cache persistente"],
        ], [2.5, 4.5, 4.2, 4.5],
    ))
    story.append(callout(
        "GPU de vídeo não é GPU de modelos",
        "Para HV7, gpu-video é preferido e cpu-video é o fallback. "
        "Um host separado usa WORKER_CLASS=gpu-video; o runner habilita HIDEVIDEO_GPU_ACCELERATION=1. "
        "Após probe, h264_nvenc acelera apenas os caminhos que reencodam vídeo; libx264 é o fallback. "
        "NumPy/OpenCV e DSP de áudio não passam automaticamente à GPU. No HV7, o mux final usa -c:v copy. "
        "Confira worker_class e video_encoder no resultado. A API/fila permanece na Contabo; "
        "o host GPU acessa o mesmo PostgreSQL e R2 com segredos privados, nunca publicados neste guia. "
        "Runbook: docs/gpu-video-worker-runbook.md.", CYAN,
    ))
    story.append(callout(
        "Limite de interpretação",
        "Tamanho do arquivo não equivale à memória em execução. Gradientes, ativações, frames e ensembles "
        "podem multiplicar o consumo. Valide capacidades com mídia representativa antes da produção.", AMBER,
    ))
    story.append(rule())
    story.append(para(
        "Fonte: packaging/model_manifest.json, backend/models/ensemble_registry.py, "
        "backend/core/execution_policy.py e backend/workers/runner.py.", SMALL,
    ))
    return build_pdf(OUTPUT, "Modelos e artefatos de IA - HideVideo", "Catálogo técnico-operacional", story)


if __name__ == "__main__":
    print(f"PDF gerado: {build()}")
