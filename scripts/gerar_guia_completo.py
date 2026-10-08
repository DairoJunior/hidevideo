"""Regenera o guia funcional dos módulos a partir do contrato atual do produto."""

from __future__ import annotations

from pathlib import Path

from reportlab.platypus import KeepTogether

from pdf_theme import (
    AMBER, BLUE, CYAN, GREEN, RED, BODY, H1, H2, H3, SMALL,
    build_pdf, bullet, callout, cover, data_table, para, rule, section_break,
)

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/Guia_Completo_Modulos.pdf"


def module(story, name, subtitle, summary, engine, execution, controls, evidence, color=BLUE):
    story.append(KeepTogether([
        para(name, H2),
        para(f"<b>{subtitle}</b> - {summary}"),
        data_table(
            ["Motor", "Execução", "Controles principais"],
            [[engine, execution, controls]], [5.0, 3.3, 7.4], color,
        ),
        callout("O que o resultado informa", evidence, color),
    ]))


def build() -> Path:
    story: list = []
    cover(
        story,
        "Guia completo dos módulos",
        "Contrato atual dos 10 módulos, execução local/nuvem, evidências e limites operacionais",
        "2026.10",
    )
    story.append(para(
        "Este guia foi reescrito para o sistema atual. Ele descreve os módulos que a interface "
        "realmente publica, as classes de worker que podem executá-los e as evidências devolvidas "
        "ao usuário. O foco é operacional: o que cada fluxo faz, do que depende e como interpretar "
        "o resultado sem transformar intenção experimental em garantia."
    ))
    story.append(callout(
        "Escopo responsável",
        "Os modos adversariais são laboratórios de robustez e privacidade para uso autorizado. "
        "Resultados dependem da mídia, do modelo, da intensidade e da recompressão. Nenhum modo "
        "garante comportamento em plataformas ou classificadores externos.", AMBER,
    ))
    story.append(para("O que mudou desde a edição anterior", H1))
    for text in [
        "O catálogo cresceu de 6 para 10 módulos: HV1-HV7, Hide Image 1/2 e Ferramentas de Mídia.",
        "HV2 ganhou perfis de assinatura DCT/QIM com métricas observadas no arquivo entregue.",
        "HV5 ganhou triagem defensiva, streaming com memória limitada e validação de saída.",
        "HV6 passou a ser CPU-only, com cobertura facial, integral ou híbrida.",
        "HV2/HV7 podem usar gpu-video para aceleração opcional do encode visual; DSP de áudio continua em CPU.",
        "Metadados agora usam modos fechados: preservar, remover, simular iPhone e simular celular.",
        "A nuvem usa PostgreSQL/Supabase, R2 e workers separados por capability.",
    ]:
        story.append(bullet(text))

    story.append(section_break())
    story.append(para("1. Mapa rápido", H1))
    story.append(data_table(
        ["Módulo", "Objetivo atual", "Hardware", "Worker web"],
        [
            ["HV1", "Experimento visual por gradientes", "GPU/MPS", "model-lab"],
            ["HV2", "LSB e assinatura mensurável", "CPU; NVENC opcional", "cpu-video / gpu-video"],
            ["HV3", "Áudio e OCR", "GPU/MPS", "model-lab"],
            ["HV4", "Laboratório ASR Whisper", "GPU/MPS", "model-lab"],
            ["HV5", "Proteção adaptativa em streaming", "GPU", "model-lab"],
            ["HV6", "Cobertura visual controlada", "CPU + FFmpeg", "cpu-video"],
            ["HV7", "Visual HV2 + áudio 5.1", "CPU; NVENC opcional", "cpu-video / gpu-video / cpu-audio"],
            ["Hide Image 1", "Perturbação de imagem", "GPU/MPS", "model-lab"],
            ["Hide Image 2", "Imagem multiobjetivo", "GPU/MPS", "model-lab"],
            ["Media Tools", "Metadados e ruído visual", "CPU + FFmpeg", "cpu-video"],
        ], [2.5, 6.4, 3.2, 3.6],
    ))
    story.append(callout(
        "Rotas de execução",
        "A interface aceita Automático, Neste computador e Nuvem. Execução nativa exige o "
        "HideVideo Desktop e capabilities suficientes. Na web, jobs são enfileirados para a classe "
        "de worker compatível; um worker não deve reivindicar módulos de outra classe.", CYAN,
    ))

    story.append(section_break())
    story.append(para("2. Módulos visuais baseados em modelos", H1))
    module(
        story, "HV1 - Adversarial", "Laboratório visual completo",
        "Combina objetivos de YOLO e CLIP, com recursos opcionais de ensemble, face, OCR, hash, diversidade e robustez à compressão.",
        "PyTorch, YOLO, CLIP e modelos auxiliares", "GPU CUDA ou MPS; fallback CPU não é a rota recomendada",
        "método, qualidade, epsilon, alvo semântico e camadas opcionais",
        "Comparação antes/depois, parâmetros executados e arquivos de saída. A leitura deve ser white-box: efeito contra o modelo executado, não promessa externa.", BLUE,
    )
    module(
        story, "HV3 - Áudio + OCR", "Foco em fala e texto visível",
        "Mantém o fluxo de ataque visual concentrado em OCR e adiciona perturbação de áudio. O contrato atual ainda exige a classe model-lab.",
        "Backbone OCR, cadeia de áudio e reconstrução", "GPU/MPS no perfil publicado",
        "qualidade visual, intensidade e modo de áudio",
        "Relata configuração aplicada e valida o arquivo final. Resultados de OCR/ASR dependem do modelo e da recompressão.", CYAN,
    )
    module(
        story, "HV4 - Laboratório ASR", "Whisper local",
        "Compara um áudio de referência com uma perturbação direcionada a um texto alvo usando o modelo Whisper selecionado.",
        "Whisper tiny, base ou small", "model-lab; GPU/MPS recomendado",
        "texto alvo, idioma, modelo, epsilon e passos",
        "SNR, norma da perturbação e transcrição observada. O relatório vale para o modelo executado, não para serviços externos.", AMBER,
    )
    module(
        story, "HV5 - Proteção adaptativa", "Streaming e defesa em camadas",
        "Primeiro faz triagem defensiva; depois aplica estágio adversarial, diversidade, robustez à compressão, LSB e camadas opcionais de ruído e áudio.",
        "OpenNSFW, YOLO, CLIP, ResNet50, LSB e FFmpeg", "GPU model-lab",
        "perfil light/balanced, faixa de compressão, diversidade, áudio, ruído e metadados",
        "Informa triagem, streaming, camadas executadas e valida duração, frames e presença de áudio. Conteúdo bloqueado termina sem resultado transformado.", RED,
    )
    module(
        story, "Hide Image 1", "Imagem adversarial",
        "Aplica o fluxo principal de perturbação a uma imagem única com objetivos YOLO/CLIP.",
        "YOLO + CLIP", "GPU/MPS model-lab",
        "método, qualidade, epsilon e alvo",
        "Entrega imagem e métricas do modelo executado; não inclui semântica de vídeo ou áudio.", BLUE,
    )
    module(
        story, "Hide Image 2", "Imagem multiobjetivo",
        "Combina objetivos de rosto, OCR, conteúdo e hash em uma única imagem.",
        "Modelos visuais auxiliares", "GPU/MPS model-lab",
        "força e objetivos habilitados",
        "Relata somente os objetivos realmente executados e o arquivo final validado.", BLUE,
    )

    story.append(section_break())
    story.append(para("3. Módulos CPU e mídia", H1))
    module(
        story, "HV2 - LSB e assinatura", "Experimento estatístico mensurável",
        "O modo clássico altera bits baixos. Os perfis lsb_dct e dct_qim_ecc incorporam payload em coeficientes DCT e medem recuperação no arquivo entregue.",
        "NumPy, OpenCV, DCT/QIM e Hamming(7,4)", "cpu-video; gpu-video opcional no encode",
        "classic, lsb_dct ou dct_qim_ecc; parâmetros são definidos pelo servidor",
        "Acurácia de bits, consistência temporal, payload recuperado e CRC quando aplicável. Percentuais históricos da interface não são resultados do job.", GREEN,
    )
    story.append(data_table(
        ["Perfil HV2", "Composição", "Evidência"],
        [
            ["classic", "LSB cloak/embed", "Relatório LSB do arquivo final"],
            ["lsb_dct", "LSB + DCT parity QIM", "Payload e acurácia observada"],
            ["dct_qim_ecc", "DCT QIM + 5 réplicas + Hamming/CRC", "Payload, CRC e correções ECC"],
        ], [3.0, 6.2, 6.5], GREEN,
    ))
    module(
        story, "HV6 - Cobertura visual", "CPU-only e memória limitada",
        "Aplica transformação visual limitada por intensidade e escolhe cobertura facial, quadro inteiro ou híbrida. Se não houver face, a política contínua usa fallback global; a estrita interrompe.",
        "OpenCV, NumPy, face tracking e FFmpeg", "CPU + FFmpeg, worker cpu-video",
        "strategy, strength, face policy, ruído, áudio e metadados",
        "Registra fallback, falhas do detector, frames sem região facial e reutilização de tracking. Os toggles OCR/content/hash são alvos declarados; o motor atual aplica uma transformação visual CPU compartilhada.", CYAN,
    )
    story.append(section_break())
    module(
        story, "HV7 - Visual e áudio", "Base HV2 + áudio AAC 5.1",
        "Processa a base visual HV2 antes do áudio 5.1. O mux final usa -c:v copy e não reencoda o vídeo já renderizado. DSP e áudio permanecem em CPU.",
        "HV2 + DSP NumPy + FFmpeg/ffprobe", "gpu-video opcional; cpu-video/cpu-audio como fallback",
        "proteção HV2, variações/edições, MP3 secundário e ganho LFE",
        "Valida streams, duração, vídeo copiado no mux final e áudio AAC 5.1. Registra o encoder da base visual e as variações concluídas.", GREEN,
    )
    module(
        story, "Ferramentas de Mídia", "Sem modelos de IA",
        "Processa vídeo ou imagem com metadados e ruído visual. Sem ruído, vídeo é copiado antes da etapa de metadados.",
        "OpenCV + FFmpeg", "CPU, worker cpu-video",
        "ruído gaussiano/uniforme/sal e pimenta; metadados e seed",
        "Distingue mídia, confirma ausência de processamento por modelo e descreve ruído/metadados executados.", GREEN,
    )
    story.append(para("Escolha rápida entre os módulos CPU", H2))
    story.append(data_table(
        ["Necessidade", "Use", "Motivo"],
        [
            ["Assinatura mensurável", "HV2", "Relata recuperação, consistência e CRC conforme o perfil"],
            ["Cobertura visual em vídeo", "HV6", "Streaming CPU com face tracking e fallback explícito"],
            ["Visual HV2 + áudio 5.1", "HV7", "Copia a base visual já renderizada no mux final"],
            ["Privacidade/acabamento", "Media Tools", "Metadados e ruído sem executar modelos"],
        ], [5.0, 2.5, 8.2], GREEN,
    ))

    story.append(section_break())
    story.append(para("4. Áudio, metadados e ruído", H1))
    story.append(para("Perfis de áudio", H2))
    story.append(data_table(
        ["Perfil", "Transformações", "Intensidade padrão"],
        [
            ["gentle", "psycho", "0.20"],
            ["balanced", "noise, jitter, psycho", "0.35"],
            ["complete", "noise, jitter, psycho, pitch, formant, notch, room", "0.50"],
            ["custom", "subconjunto validado das sete transformações", "definida no pedido"],
        ], [3.0, 9.2, 3.5], CYAN,
    ))
    story.append(para(
        "combined é um alias legado para noise+jitter; all expande para o perfil completo. "
        "Todos os perfis atuais são CPU-only e aceitam seed para reprodutibilidade quando o módulo expõe o campo.", SMALL,
    ))
    story.append(para("Metadados", H2))
    for text in [
        "preserve: mantém as informações existentes.",
        "strip: remove metadados do arquivo final.",
        "simulate_iphone: gera perfil explicitamente marcado como simulado de dispositivo Apple.",
        "simulate_mobile: gera perfil simulado Apple, Samsung, Google ou Xiaomi.",
        "Localização simulada só é incluída quando a opção específica está habilitada.",
    ]:
        story.append(bullet(text))
    story.append(callout(
        "Mudança de vocabulário",
        "O alias antigo spoof é normalizado para simulate_mobile. A interface e os relatórios devem dizer "
        "simulado, nunca apresentar os dados gerados como origem real.", AMBER,
    ))
    story.append(para("Ruído visual", H2))
    story.append(data_table(
        ["Tipo", "Comportamento", "Uso cuidadoso"],
        [
            ["gaussian", "Variações concentradas perto de zero", "Mais discreto em baixa intensidade"],
            ["uniform", "Variações equiprováveis dentro da faixa", "Distribuição mais homogênea"],
            ["salt_pepper", "Pixels impulsivos pretos/brancos", "Mais visível; use baixa intensidade"],
        ], [3.0, 7.1, 5.6], GREEN,
    ))

    story.append(section_break())
    story.append(para("5. Arquitetura web distribuída", H1))
    story.append(data_table(
        ["Componente", "Responsabilidade", "Não deve fazer"],
        [
            ["Web/API", "Auth, upload, presigned URLs, jobs, resultados e UI", "Executar modelos pesados no processo web"],
            ["PostgreSQL/Supabase", "Usuários, uploads, jobs, leases, billing, migrations", "Armazenar mídia binária"],
            ["R2", "Uploads, resultados e releases de modelos", "Coordenar estado transacional"],
            ["cpu-video", "HV2, HV6, HV7 e Media Tools", "Reivindicar jobs model-lab"],
            ["gpu-video", "Somente HV2 e HV7; encode NVENC opcional", "Reivindicar HV1/HV3/HV4/HV5 ou imagens"],
            ["cpu-audio", "HV7", "Reivindicar módulos fora da capability"],
            ["model-lab GPU", "HV1, HV3, HV4, HV5 e imagens", "Baixar pesos não verificados em runtime"],
        ], [3.1, 7.1, 5.5], BLUE,
    ))
    story.append(callout(
        "Aceleração opcional e verificável",
        "gpu-video exige host NVIDIA separado com runtime CUDA e FFmpeg NVENC utilizável. "
        "WORKER_CLASS=gpu-video e HIDEVIDEO_GPU_ACCELERATION=1 são exemplos de configuração; "
        "o runner habilita a flag por classe. O encoder é h264_nvenc apenas após probe bem-sucedido; "
        "sem suporte, usa libx264. Nem todo caminho reencoda vídeo: cópia de streams não usa NVENC. "
        "Confira worker_class e video_encoder no resultado. Contabo mantém API/fila e cpu-video; "
        "o host GPU compartilha PostgreSQL e R2 por credenciais privadas. Runbook: docs/gpu-video-worker-runbook.md.", CYAN,
    ))
    story.append(para("Fluxo de um job", H2))
    for text in [
        "1. O navegador autentica, valida o arquivo e cria upload multipart quando habilitado.",
        "2. O arquivo vai ao R2; o banco recebe upload, owner e checksum/estado.",
        "3. A API cria o job com módulo e worker_class compatível.",
        "4. O worker reivindica lease, baixa para workspace temporário e renova heartbeat.",
        "5. O pipeline valida a saída, envia o resultado ao R2 e conclui o job de forma atômica.",
        "6. A UI acompanha status e apresenta somente evidências realmente observadas.",
    ]:
        story.append(bullet(text))
    story.append(callout(
        "Falha segura",
        "Lease perdido impede conclusão; resultado órfão é removido. Worker GPU sem modelos verificados não aceita jobs. "
        "Banco fora da revisão esperada coloca a web em manutenção. Saídas inválidas são apagadas.", RED,
    ))

    story.append(section_break())
    story.append(para("6. Limites, validação e leitura dos resultados", H1))
    story.append(data_table(
        ["Camada", "Validação"],
        [
            ["Upload", "Tipo real, magic bytes, tamanho, duração, dimensões e limites de concorrência"],
            ["Processamento", "Contrato fechado por módulo; campos incompatíveis são rejeitados ou omitidos"],
            ["Saída", "Arquivo não vazio, frames/duração, áudio preservado quando exigido e checksum"],
            ["Relatório", "Separa parâmetros, evidência observada e limitações; admin recebe diagnóstico técnico adicional"],
            ["Retenção", "Jobs e uploads finalizados são removidos conforme política de retenção"],
        ], [3.5, 12.2],
    ))
    story.append(callout(
        "Regra de honestidade",
        "Um resultado pode confirmar que o pipeline executou, que um payload foi recuperado ou que um modelo local mudou de resposta. "
        "Isso não comprova evasão, proteção ou persistência em uma plataforma externa.", AMBER,
    ))
    story.append(para("Checklist operacional", H2))
    for text in [
        "Web: /health/live responde 200 e /health/ready confirma banco e migration 0010.",
        "R2: CORS, multipart, download e limpeza de objetos foram testados com credenciais limitadas.",
        "Workers: cada classe anuncia capabilities e processa somente seus módulos permitidos.",
        "GPU: os 16 artefatos do manifesto passam tamanho e SHA-256 antes do primeiro job.",
        "Observabilidade: falhas de lease, readiness, pipeline e upload são visíveis sem registrar segredos.",
        "Aceitação: um job real de cada classe termina, baixa e reproduz o resultado.",
    ]:
        story.append(bullet(text))
    story.append(rule())
    story.append(para(
        "Fontes principais: frontend/index.html; backend/pipeline/*; backend/core/execution_policy.py; "
        "backend/workers/runner.py; packaging/model_manifest.json. Revisão documental 2026.09.", SMALL,
    ))
    return build_pdf(OUTPUT, "Guia completo dos módulos - HideVideo", "Contrato funcional e operacional", story)


if __name__ == "__main__":
    print(f"PDF gerado: {build()}")
