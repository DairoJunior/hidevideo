"""Gera um GUIA DIDÁTICO COMPLETO (PDF) de todos os módulos e funções da ferramenta.

Diferente do HV4_Relatorio_Tecnico.pdf (que é raso/técnico), este documento explica,
de forma clara e prática, o que cada função faz, com pelo menos um exemplo por módulo,
e termina com as melhores combinações separadas por consumo de GPU.

Uso:
    venv/bin/python scripts/gerar_guia_completo.py

Saída:
    docs/Guia_Completo_Modulos.pdf
"""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ── Paleta de cores (igual ao gerar_doc_modelos.py) ──────────────
AZUL = colors.HexColor("#2563eb")
AZUL_ESCURO = colors.HexColor("#1e3a8a")
LARANJA = colors.HexColor("#fb923c")
VERDE = colors.HexColor("#22c55e")
CINZA = colors.HexColor("#64748b")
CINZA_CLARO = colors.HexColor("#f1f5f9")
VERMELHO = colors.HexColor("#ef4444")
PRETO = colors.HexColor("#0f172a")
MONO_BG = colors.HexColor("#0f172a")
ROXO = colors.HexColor("#7c3aed")

# ── Estilos ──────────────────────────────────────────────────────
styles = getSampleStyleSheet()

TITULO = ParagraphStyle(
    "TituloDoc", parent=styles["Title"], fontSize=26, textColor=AZUL_ESCURO,
    spaceAfter=6, leading=30,
)
SUBTITULO = ParagraphStyle(
    "SubtituloDoc", parent=styles["Normal"], fontSize=13, textColor=CINZA,
    alignment=TA_CENTER, spaceAfter=20,
)
H1 = ParagraphStyle(
    "H1", parent=styles["Heading1"], fontSize=18, textColor=AZUL,
    spaceBefore=18, spaceAfter=8, leading=22,
)
H2 = ParagraphStyle(
    "H2", parent=styles["Heading2"], fontSize=14, textColor=AZUL_ESCURO,
    spaceBefore=12, spaceAfter=6, leading=18,
)
H3 = ParagraphStyle(
    "H3", parent=styles["Heading3"], fontSize=11.5, textColor=ROXO,
    spaceBefore=8, spaceAfter=4, leading=15,
)
CORPO = ParagraphStyle(
    "Corpo", parent=styles["Normal"], fontSize=10.5, textColor=PRETO,
    leading=16, spaceAfter=8, alignment=TA_LEFT,
)
CORPO_BULLET = ParagraphStyle(
    "Bullet", parent=CORPO, leftIndent=16, bulletIndent=4, spaceAfter=4,
)
NOTA = ParagraphStyle(
    "Nota", parent=CORPO, fontSize=9.5, textColor=CINZA, leftIndent=10,
    borderPadding=6,
)
CODE = ParagraphStyle(
    "Code", parent=styles["Normal"], fontName="Courier", fontSize=8.5,
    textColor=colors.white, leading=12,
)
CELULA = ParagraphStyle(
    "Celula", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=PRETO,
)
CELULA_HEADER = ParagraphStyle(
    "CelulaHeader", parent=CELULA, textColor=colors.white, fontSize=9,
    alignment=TA_CENTER,
)


def p(txt, style=CORPO):
    return Paragraph(txt, style)


def bullet(txt):
    return Paragraph(f"•&nbsp;&nbsp;{txt}", CORPO_BULLET)


def linha():
    return HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e2e8f0"),
                      spaceBefore=6, spaceAfter=10)


def caixa(titulo, texto, cor=AZUL):
    """Caixa de destaque colorida."""
    data = [[Paragraph(f"<b>{titulo}</b><br/><br/>{texto}", CELULA)]]
    t = Table(data, colWidths=[16 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CINZA_CLARO),
        ("BOX", (0, 0), (-1, -1), 1.5, cor),
        ("LINEBEFORE", (0, 0), (0, -1), 4, cor),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    return t


def exemplo(texto):
    """Caixa de exemplo prático (fundo escuro, estilo terminal/código)."""
    data = [[Paragraph(texto, CODE)]]
    t = Table(data, colWidths=[16 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), MONO_BG),
        ("BOX", (0, 0), (-1, -1), 1, VERDE),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    return t


def funcao(story, titulo, o_que, na_pratica, exemplo_txt, cor=AZUL_ESCURO):
    """Bloco padrão: título + 'O que é' + 'O que faz na prática' + exemplo."""
    story.append(p(titulo, H3))
    story.append(p(f"<b>O que é:</b> {o_que}", CORPO))
    story.append(p(f"<b>O que faz na prática:</b> {na_pratica}", CORPO))
    story.append(exemplo(f"<b>Exemplo:</b><br/>{exemplo_txt}"))
    story.append(Spacer(1, 0.25 * cm))


def build():
    out_dir = Path(__file__).resolve().parent.parent / "docs"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "Guia_Completo_Modulos.pdf"

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        topMargin=2 * cm, bottomMargin=2 * cm,
        leftMargin=2.5 * cm, rightMargin=2.5 * cm,
        title="Guia Completo dos Módulos - Adversarial Video Tool",
    )

    story = []

    # ══════════════════════════════════════════════════════════════
    # CAPA
    # ══════════════════════════════════════════════════════════════
    story.append(Spacer(1, 1 * cm))
    story.append(p("Guia Completo dos Módulos", TITULO))
    story.append(p("O que cada função é, o que ela faz na prática, exemplos, "
                   "e as melhores combinações por consumo de GPU", SUBTITULO))
    story.append(linha())

    story.append(p(
        "Este guia foi escrito a partir do <b>código-fonte real</b> do projeto. "
        "Ele cobre os 6 modos da ferramenta (HV1, HV2, HV3, HV4, Hide Image 1 e "
        "Hide Image 2) e cada função por dentro deles, de forma didática: primeiro "
        "o que a função é, depois o que ela faz na prática e, por fim, um exemplo "
        "concreto. No final, você encontra as melhores combinações separadas em "
        "\"exige mais GPU\" e \"usa menos GPU\".", CORPO))

    story.append(caixa(
        "Nota importante de honestidade",
        "A eficácia descrita aqui é medida em cenário <b>white-box</b> — ou seja, "
        "contra os modelos exatos que a ferramenta ataca. Contra modelos "
        "desconhecidos, ou após recompressão pesada de plataformas, a eficácia "
        "diminui. Frases como \"quebra o reconhecimento\" descrevem a <b>intenção "
        "de projeto</b>, não uma garantia medida em todos os cenários.",
        LARANJA))

    # ── Índice ──
    story.append(p("Índice", H2))
    for item in [
        "1. Visão geral dos 6 modos",
        "2. HV1 — Perturbação Adversarial (todos os sub-ataques)",
        "3. HV2 — Esteganografia LSB",
        "4. HV3 — Áudio + OCR",
        "5. HV4 — Ataque ASR (Whisper)",
        "6. Perturbação de Áudio (9 modos)",
        "6.1 Ruído de imagem (Gaussiano / Uniforme / Sal e Pimenta)",
        "7. Metadados (limpar / falsificar)",
        "8. Hide Image 1 e 2",
        "9. MELHORES COMBINAÇÕES (mais GPU vs menos GPU)",
    ]:
        story.append(bullet(item))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 1 — VISÃO GERAL
    # ══════════════════════════════════════════════════════════════
    story.append(p("1. Visão geral dos 6 modos", H1))
    story.append(p("Cada \"modo\" (Hide Video / Hide Image) combina um conjunto de "
                   "funções para um objetivo diferente.", CORPO))

    header = [
        Paragraph("<b>Modo</b>", CELULA_HEADER),
        Paragraph("<b>O que faz</b>", CELULA_HEADER),
        Paragraph("<b>Técnica principal</b>", CELULA_HEADER),
        Paragraph("<b>GPU?</b>", CELULA_HEADER),
    ]
    rows = [
        ["HV1", "Engana detectores de IA no vídeo (objetos, cena, rosto, texto, conteúdo)", "Perturbação adversarial (PGD/FGSM)", "Ajuda muito"],
        ["HV2", "Muda a 'impressão digital' estatística do arquivo", "Esteganografia LSB (bits)", "Não"],
        ["HV3", "Foca em legendas/texto do vídeo + áudio", "OCR + perturbação de áudio", "Não (leve)"],
        ["HV4", "Faz a transcrição automática (Whisper) ouvir outro texto", "Ataque adversarial de ASR", "Não (CPU)"],
        ["Hide Image 1", "Perturbação adversarial em uma imagem", "PGD/FGSM em imagem", "Ajuda"],
        ["Hide Image 2", "Todos os ataques de imagem combinados", "Multi-objetivo em imagem", "Sim"],
    ]
    table_data = [header]
    for r in rows:
        table_data.append([Paragraph(c, CELULA) for c in r])

    tabela = Table(table_data, colWidths=[2.2 * cm, 6.2 * cm, 4.4 * cm, 2.2 * cm])
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA_CLARO]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tabela)

    story.append(caixa(
        "Como ler o resto do guia",
        "Para cada função você verá 3 partes: <b>O que é</b> (a definição simples), "
        "<b>O que faz na prática</b> (o efeito real no vídeo/imagem) e um "
        "<b>Exemplo</b> em caixa escura (um caso de uso concreto).",
        VERDE))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 2 — HV1
    # ══════════════════════════════════════════════════════════════
    story.append(p("2. HV1 — Perturbação Adversarial", H1))
    story.append(p("O HV1 é o modo mais completo. Ele soma vários \"sub-ataques\", "
                   "cada um mirando um detector de IA diferente. Você liga/desliga cada "
                   "um e ajusta seu peso (lambda). O motor combina os gradientes de todos "
                   "num único passo PGD/FGSM. Arquivo: "
                   "<font name='Courier'>backend/attacks/combined_attack.py</font>.", CORPO))

    funcao(
        story, "YOLO attack (suppress / misclassify)",
        "Ataque contra o YOLOv8n, o detector de objetos (pessoas, carros, animais — "
        "80 classes). Roda a 640x640.",
        "No modo <b>suppress</b>, empurra os pixels para que o YOLO pare de detectar "
        "os objetos (caixas somem). No modo <b>misclassify</b>, faz o YOLO trocar a "
        "classe (ex.: ver um objeto onde há uma pessoa).",
        "Você tem um vídeo com pessoas. Liga YOLO em modo <b>suppress</b> com "
        "eps=4/255. Depois, ao rodar um detector, as caixas de 'person' não aparecem "
        "mais, mas para o olho humano o vídeo é idêntico.",
    )

    funcao(
        story, "CLIP attack (targeted text)",
        "Ataque contra o CLIP (ViT-B/32, 224x224), que entende o 'significado' da cena "
        "comparando a imagem com frases de texto.",
        "Empurra a imagem para longe do texto original e em direção a um "
        "<b>texto-alvo falso</b>. Assim, sistemas que usam CLIP descrevem a cena de "
        "forma errada.",
        "Original: 'a person dancing'. Alvo (clip_target_text): 'an empty room'. "
        "Após o ataque, o CLIP passa a associar o frame à 'sala vazia' com maior "
        "confiança do que à cena real.",
    )

    funcao(
        story, "Face attack (disrupt / impersonate)",
        "Ataque contra reconhecimento facial. Usa embeddings de identidade (vetores de "
        "512 números) de modelos como ArcFace (ResNet50), CosFace (ResNet34) e AdaFace "
        "(MobileNetV3), a 112x112.",
        "No modo <b>disrupt</b>, afasta o embedding do rosto do seu próprio original "
        "(o sistema deixa de reconhecer a pessoa). No modo <b>impersonate</b>, aproxima "
        "o embedding de um rosto de referência (o sistema 'acha' que é outra pessoa). "
        "Opções avançadas: <b>ensemble</b> (3 modelos juntos), <b>freq_attack</b> "
        "(perturba no domínio de frequência via FFT) e <b>makeup_attack</b>.",
        "face_attack=True, face_mode='disrupt', face_ensemble=True. O rosto no vídeo "
        "continua igual para humanos, mas ArcFace+CosFace+AdaFace não conseguem casar "
        "a identidade com o banco de referência.",
    )

    funcao(
        story, "OCR attack",
        "Ataque contra detecção de texto (DBNet com backbone ResNet18, a 640x640) — a "
        "base de leitores automáticos de legendas/textos na imagem.",
        "Perturba a região do texto para que o detector de OCR <b>não encontre/leia</b> "
        "o texto, enquanto humanos continuam lendo normalmente.",
        "Vídeo com legenda embutida. Liga ocr_attack=True, lambda_ocr=0.3. O leitor "
        "automático passa a falhar em extrair a legenda; a legenda continua visível "
        "para você.",
    )

    funcao(
        story, "NSFW attack",
        "Ataque contra o classificador de conteúdo adulto (MobileNetV2, 224x224), que "
        "decide 'seguro' vs 'adulto'.",
        "Suprime a confiança do classificador para reduzir a pontuação de 'conteúdo "
        "adulto' (evasão de moderação).",
        "nsfw_attack=True, lambda_nsfw=0.4. A pontuação NSFW do frame cai; a imagem "
        "não muda visivelmente.",
    )
    story.append(p("<i>Observação de escopo:</i> reduzir a pontuação de um classificador "
                   "NSFW é um recurso de <b>evasão de moderação</b>. O guia documenta o "
                   "comportamento; a decisão de uso é responsabilidade de quem opera a "
                   "ferramenta.", NOTA))

    story.append(PageBreak())

    # HV1 — robustez / avançados
    story.append(p("2.1 HV1 — funções de robustez e avançadas", H2))

    funcao(
        story, "Hash attack (pHash / dHash)",
        "Ataque contra hashes perceptuais (pHash e dHash), usados por plataformas para "
        "identificar cópias de um mesmo conteúdo.",
        "Maximiza a <b>distância de Hamming</b> entre o hash do frame perturbado e o "
        "hash original, de forma diferenciável — muda o 'fingerprint' perceptual sem "
        "mudar a aparência.",
        "hash_attack=True, lambda_hash=0.3. Duas cópias visualmente idênticas passam a "
        "ter hashes perceptuais diferentes, dificultando o match automático.",
        cor=ROXO,
    )

    funcao(
        story, "Embedding diversity (anti-clustering)",
        "Empurra os embeddings do CLIP dos frames para <b>longe uns dos outros</b> "
        "(distância de cosseno).",
        "Impede que sistemas de busca agrupem (cluster) frames do mesmo vídeo pela "
        "similaridade de embedding.",
        "embedding_diversity=True, lambda_diversity=0.3. Frames que antes caíam no "
        "mesmo 'grupo' de embeddings ficam espalhados no espaço vetorial.",
        cor=ROXO,
    )

    funcao(
        story, "Compression robust (EOT / JPEG diferenciável)",
        "Torna a perturbação resistente à recompressão, simulando JPEG diferenciável "
        "com qualidade variando (~50-95) via EOT (Expectation Over Transformation).",
        "Otimiza a perturbação para que ela <b>sobreviva</b> à compressão que as "
        "plataformas aplicam ao re-encodar o vídeo.",
        "compression_robust=True. A perturbação continua ativa mesmo depois de o vídeo "
        "ser recomprimido em qualidade 70, em vez de sumir.",
        cor=ROXO,
    )

    funcao(
        story, "UAP (Universal Adversarial Perturbation)",
        "Calcula UMA perturbação universal a partir de uma amostra de frames e a "
        "reaplica em todos os quadros.",
        "Em vez de otimizar cada frame (lento), otimiza uma perturbação única — muito "
        "mais rápido, ideal para CPU. É o coração do preset <b>vps_cpu</b>.",
        "uap_mode=True, uap_sample_size=15, uap_epochs=3. O tempo de processamento cai "
        "bastante porque o motor não recalcula quadro a quadro.",
        cor=ROXO,
    )

    funcao(
        story, "Ensemble attack (transferabilidade)",
        "Ataca vários modelos ao mesmo tempo (padrão: yolov8n + ViT-B/32 + resnet50), "
        "somando seus gradientes.",
        "Aumenta a chance de a perturbação <b>transferir</b> para modelos que não são "
        "exatamente os atacados (melhor generalização black-box).",
        "ensemble_enabled=True. A perturbação tende a atrapalhar também detectores "
        "parecidos que não estavam na lista original.",
        cor=ROXO,
    )

    story.append(p("2.2 Como combinar os pesos (lambda) e presets", H2))
    story.append(bullet("<b>Pesos (lambda):</b> yolo, clip, hash, diversity, nsfw, ocr, "
                        "face — cada um de 0 a 1. Padrões: yolo/clip 0.5; hash/diversity/ocr/face 0.3; nsfw 0.4."))
    story.append(bullet("<b>eps</b> (força): padrão 4/255 (máx 32/255). Maior = mais forte "
                        "e mais visível."))
    story.append(bullet("<b>Presets de qualidade</b> (backend/config.py):"))
    story.append(bullet("&nbsp;&nbsp;• <b>preview</b>: FGSM, keyframe 30, 1 passo — só pré-visualizar."))
    story.append(bullet("&nbsp;&nbsp;• <b>fast</b>: FGSM, keyframe 5, 1 passo — rápido."))
    story.append(bullet("&nbsp;&nbsp;• <b>standard</b>: PGD, keyframe 5, 10 passos — equilíbrio."))
    story.append(bullet("&nbsp;&nbsp;• <b>high</b>: PGD, keyframe 1, 20 passos — máxima qualidade (mais GPU)."))
    story.append(bullet("&nbsp;&nbsp;• <b>vps_cpu</b>: PGD 1 passo + UAP — feito para servidores sem GPU."))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 3 — HV2
    # ══════════════════════════════════════════════════════════════
    story.append(p("3. HV2 — Esteganografia LSB", H1))
    story.append(p("Não usa modelos de IA — trabalha diretamente nos bits menos "
                   "significativos (LSB) dos pixels. Roda 100% em NumPy/CPU. Arquivo: "
                   "<font name='Courier'>backend/attacks/lsb_attack.py</font>.", CORPO))

    funcao(
        story, "Modo cloak (adaptativo ao conteúdo)",
        "Manipula os LSBs de forma adaptativa, mais forte em regiões escuras, mirando "
        "um viés estatístico alvo (target_bias ~0.35).",
        "Mascara a <b>assinatura estatística</b> do vídeo (o padrão de bits que "
        "delataria a origem/edição), tornando a classificação automática menos "
        "confiável. Mudanças de ±1 no valor do pixel — invisíveis.",
        "lsb_mode='cloak', lsb_intensity=0.8, lsb_affect_bits=1. O histograma de LSBs "
        "muda o suficiente para confundir análises estatísticas, sem alterar a imagem "
        "para o olho.",
    )
    funcao(
        story, "Modo embed (padrão pseudoaleatório)",
        "Insere um padrão de ruído nos LSBs (pode afetar 1 a 3 bits).",
        "Adiciona informação nos bits baixos para embaralhar análises que dependem da "
        "estatística fina dos pixels.",
        "lsb_mode='embed', lsb_affect_bits=2. Dois bits menos significativos recebem um "
        "padrão controlado por seed, reproduzível.",
    )

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 4 — HV3
    # ══════════════════════════════════════════════════════════════
    story.append(p("4. HV3 — Áudio + OCR", H1))
    story.append(p("Modo leve e focado: combina o ataque de OCR (texto) com a "
                   "perturbação de áudio. O orquestrador força a configuração para "
                   "priorizar o texto.", CORPO))
    story.append(bullet("Força <font name='Courier'>target_model='both'</font>, "
                        "<font name='Courier'>lambda_yolo=0</font>, "
                        "<font name='Courier'>lambda_clip=0</font>, "
                        "<font name='Courier'>ocr_attack=True</font>."))
    story.append(bullet("YOLO/CLIP são carregados só para a comparação 'antes/depois'; "
                        "o ataque em si calcula apenas o OCR — por isso é leve."))
    story.append(exemplo(
        "<b>Exemplo:</b><br/>Vídeo com narração e legendas. HV3 perturba o texto "
        "(OCR não lê a legenda) e aplica perturbação de áudio (modo 'combined'). "
        "Roda bem em CPU, sem YOLO/CLIP/Face pesando."))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 5 — HV4
    # ══════════════════════════════════════════════════════════════
    story.append(p("5. HV4 — Ataque ASR (Whisper)", H1))
    story.append(p("Ataque adversarial de transcrição automática. Dado um áudio "
                   "original (Texto A) e um texto-alvo (Texto B), otimiza uma "
                   "perturbação quase inaudível para que o Whisper transcreva o Texto B, "
                   "enquanto o humano ainda ouve o Texto A. Arquivo: "
                   "<font name='Courier'>backend/audio/asr_attack.py</font>. "
                   "(Um relatório técnico dedicado já existe em "
                   "<font name='Courier'>HV4_Relatorio_Tecnico.pdf</font>.)", CORPO))
    funcao(
        story, "Ataque targeted de ASR (estilo Carlini & Wagner)",
        "Otimização PGD/Adam sobre a perturbação delta, usando teacher-forcing do "
        "texto-alvo e perda de entropia cruzada no decoder do Whisper. Processa em "
        "janelas de 30s.",
        "Faz a transcrição automática 'ouvir' o Texto B mesmo com o áudio soando como "
        "o Texto A. A perturbação é limitada por epsilon (L-infinito) para ficar quase "
        "inaudível.",
        "hv4_target_text='texto desejado', hv4_model='tiny', hv4_epsilon=0.01, "
        "hv4_steps=150. O Whisper transcreve o Texto B; a métrica SNR/Linf mostra o "
        "quão inaudível ficou.",
    )
    story.append(caixa(
        "Limitação honesta do HV4",
        "É um ataque <b>white-box</b> contra o Whisper específico atacado. Contra "
        "outros modelos de ASR, ou após recompressão de áudio, a eficácia cai. "
        "Não é uma garantia universal.",
        LARANJA))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 6 — ÁUDIO
    # ══════════════════════════════════════════════════════════════
    story.append(p("6. Perturbação de Áudio (9 modos)", H1))
    story.append(p("Aplica alterações imperceptíveis na trilha de áudio para atrapalhar "
                   "análises de IA de fala/áudio. Tudo em <b>NumPy puro (CPU)</b> — sem "
                   "scipy/librosa/torchaudio. Arquivo: "
                   "<font name='Courier'>backend/audio/audio_perturb.py</font>.", CORPO))

    audio_modes = [
        ("noise", "Ruído de alta frequência (>14kHz), quase inaudível para humanos.",
         "Confunde espectrogramas usados por classificadores de áudio.",
         "audio_mode='noise' — adiciona energia acima de 14kHz; você não ouve diferença."),
        ("jitter", "Micro deslocamentos temporais.",
         "Quebra o alinhamento fonético que sistemas de fala usam.",
         "audio_mode='jitter' — pequenos 'tremores' no tempo desalinham o reconhecimento."),
        ("psycho", "Mascaramento psicoacústico: ruído escondido abaixo do limiar de percepção.",
         "Injeta perturbação onde o ouvido humano não percebe, mas a IA sim.",
         "audio_mode='psycho' — ruído colocado 'na sombra' de sons mais fortes."),
        ("pitch", "Micro-deslocamento de pitch (tom).",
         "Muda sutilmente o tom para quebrar features de ASR/speaker-ID.",
         "audio_mode='pitch' — leve variação de tom, imperceptível numa fala normal."),
        ("formant", "Perturbação de formantes (ressonâncias vocais) via LPC (Levinson-Durbin).",
         "Mira as ressonâncias que identificam o falante, dificultando speaker-ID.",
         "audio_mode='formant' — altera formantes; a voz soa igual, mas o 'perfil' muda."),
        ("notch", "Injeção de notch espectral (artefatos IIR de banda estreita).",
         "Cria buracos finos no espectro, invisíveis ao ouvido.",
         "audio_mode='notch' — filtros estreitos removem faixas específicas."),
        ("room", "Spoofing de resposta ao impulso da sala (reverb sintético/RIR).",
         "Simula um ambiente acústico diferente para confundir modelos de autenticidade.",
         "audio_mode='room' — adiciona um reverb sutil como se fosse outra sala."),
        ("combined", "Ruído + jitter juntos (o padrão).",
         "Combinação equilibrada de duas técnicas complementares.",
         "audio_mode='combined' — padrão recomendado, bom custo-benefício."),
        ("all", "Aplica todas as técnicas em sequência.",
         "Máxima cobertura, empilhando todos os efeitos.",
         "audio_mode='all' — pitch → jitter → noise → psycho → formant → notch → room."),
    ]
    for nome, o_que, na_pratica, ex in audio_modes:
        story.append(p(f"Modo <font name='Courier'>{nome}</font>", H3))
        story.append(p(f"<b>O que é:</b> {o_que} <b>Na prática:</b> {na_pratica}", CORPO))
        story.append(exemplo(f"<b>Exemplo:</b> {ex}"))
        story.append(Spacer(1, 0.15 * cm))

    story.append(caixa(
        "Nota de honestidade sobre o áudio",
        "As descrições (\"quebra speaker-ID\", \"confunde autenticidade\") refletem a "
        "<b>intenção</b> de cada técnica conforme documentado no código. O efeito real "
        "depende do modelo-alvo e da intensidade (0.1 a 1.0).",
        LARANJA))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 6.1 — RUÍDO DE IMAGEM
    # ══════════════════════════════════════════════════════════════
    story.append(p("6.1 Ruído de imagem (Gaussiano / Uniforme / Sal e Pimenta)", H1))
    story.append(p("Ruído de imagem adiciona pequenas variações aleatórias aos pixels de "
                   "cada frame. É uma técnica clássica (usada em aumento de dados e teste "
                   "de robustez de modelos) e, aqui, pode ser aplicada aos vídeos para "
                   "degradar a 'impressão digital' visual. Existem 3 tipos disponíveis na "
                   "interface.", CORPO))
    story.append(caixa(
        "Nota de escopo (honesta)",
        "Aplicar ruído a cada frame para atrapalhar a análise automática de "
        "plataformas é uma técnica de <b>evasão</b>. Este guia documenta o que cada "
        "tipo de ruído é e como se comporta; o uso é responsabilidade de quem opera "
        "a ferramenta. A eficácia depende do modelo-alvo e cai após recompressão.",
        LARANJA))

    funcao(
        story, "Ruído Gaussiano",
        "Ruído com distribuição normal (curva de sino): a maioria das variações é "
        "pequena (perto de zero) e valores extremos são raros. Matematicamente, cada "
        "pixel recebe um valor amostrado de N(0, sigma), onde sigma cresce com a "
        "intensidade.",
        "Adiciona uma 'poeira' fina e natural sobre a imagem. É o ruído mais parecido "
        "com o de sensores de câmera reais, por isso costuma passar mais despercebido "
        "ao olho humano.",
        "Intensidade 30%: cada pixel varia ~±8 níveis (de 0-255) na média. O vídeo "
        "parece igual, mas o histograma fino de pixels muda.",
    )
    funcao(
        story, "Ruído Uniforme",
        "Ruído com distribuição uniforme: todas as variações dentro de uma faixa "
        "[-a, +a] têm a MESMA probabilidade (diferente do gaussiano, onde valores "
        "pequenos são mais prováveis).",
        "Espalha as variações de forma mais 'plana' e homogênea. Tende a ser um pouco "
        "mais perceptível que o gaussiano na mesma intensidade, porque não concentra "
        "as variações perto de zero.",
        "Intensidade 30%: cada pixel pode variar qualquer valor entre -38 e +38 com "
        "igual chance. Bom para embaralhar estatísticas de pixel de forma uniforme.",
    )
    funcao(
        story, "Sal e Pimenta",
        "Ruído impulsivo: uma fração dos pixels é trocada por preto (0, 'pimenta') ou "
        "branco (255, 'sal') de forma totalmente aleatória. A fração afetada cresce "
        "com a intensidade.",
        "Cria pontinhos pretos e brancos espalhados. É o mais visível dos três em "
        "intensidade alta, mas em intensidade baixa (poucos pixels) atrapalha "
        "detectores sem estragar a imagem para humanos.",
        "Intensidade 10%: cerca de 10% dos pixels viram preto ou branco. Em vídeo, "
        "some rápido para o olho por causa do movimento, mas confunde análise "
        "quadro-a-quadro.",
    )
    story.append(caixa(
        "Qual escolher?",
        "<b>Gaussiano</b> = mais natural e discreto (recomendado como padrão).<br/>"
        "<b>Uniforme</b> = embaralha estatísticas de forma homogênea.<br/>"
        "<b>Sal e Pimenta</b> = mais agressivo; use intensidade baixa em vídeo.<br/>"
        "Todos rodam bem em CPU (operação simples de pixels, sem GPU).",
        VERDE))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 7 — METADADOS
    # ══════════════════════════════════════════════════════════════
    story.append(p("7. Metadados (limpar / falsificar)", H1))
    story.append(p("Processa os metadados do arquivo de vídeo. Arquivo: "
                   "<font name='Courier'>backend/.../metadata_cleaner.py</font>.", CORPO))
    funcao(
        story, "Modo strip (limpar)",
        "Remove todos os metadados do arquivo (via ffmpeg map_metadata -1).",
        "Apaga informações como dispositivo, data, software e localização embutidas no "
        "arquivo.",
        "metadata_clean=True, metadata_mode='strip'. O arquivo de saída não carrega "
        "mais o EXIF/tags do original.",
    )
    funcao(
        story, "Modo spoof (falsificar)",
        "Substitui os metadados por valores falsos (dispositivos, GPS, timestamps "
        "fictícios).",
        "Faz o arquivo parecer ter vindo de outro dispositivo/local/data.",
        "metadata_mode='spoof'. O vídeo passa a declarar, por exemplo, um modelo de "
        "câmera e coordenadas GPS que não são os reais.",
    )

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 8 — HIDE IMAGE
    # ══════════════════════════════════════════════════════════════
    story.append(p("8. Hide Image 1 e 2", H1))
    story.append(p("Versões para imagem única dos ataques adversariais.", CORPO))
    story.append(p("Hide Image 1 — Perturbação adversarial simples", H3))
    story.append(p("<b>O que é:</b> aplica PGD/FGSM numa imagem única contra os "
                   "detectores selecionados (YOLO/CLIP/etc.).", CORPO))
    story.append(exemplo("<b>Exemplo:</b> uma foto que 'some' para um detector de "
                         "objetos, mas continua idêntica para humanos."))
    story.append(p("Hide Image 2 — Todos os ataques combinados", H3))
    story.append(p("<b>O que é:</b> combina todos os sub-ataques de imagem "
                   "(objeto + cena + rosto + texto + conteúdo + hash) num só passo "
                   "multi-objetivo.", CORPO))
    story.append(exemplo("<b>Exemplo:</b> uma imagem endurecida contra vários "
                         "detectores ao mesmo tempo — o mais pesado, exige GPU."))

    story.append(PageBreak())

    # ══════════════════════════════════════════════════════════════
    # SEÇÃO 9 — MELHORES COMBINAÇÕES
    # ══════════════════════════════════════════════════════════════
    story.append(p("9. Melhores combinações", H1))
    story.append(p("Duas listas: as que <b>exigem mais GPU</b> (máxima eficácia) e as "
                   "que <b>usam menos GPU</b> (leves, mas ainda muito boas).", CORPO))

    # --- Bloco A: mais GPU ---
    story.append(p("9.1 Exigem mais GPU (máxima eficácia)", H2))
    a_header = [
        Paragraph("<b>Combinação</b>", CELULA_HEADER),
        Paragraph("<b>Modelos / funções</b>", CELULA_HEADER),
        Paragraph("<b>Quando usar</b>", CELULA_HEADER),
    ]
    a_rows = [
        ["HV1 preset high (máximo)", "YOLO + CLIP + Face(ensemble) + PGD 20 passos, keyframe 1", "Quando você tem GPU e quer o ataque mais forte possível"],
        ["HV1 + robustez total", "YOLO + CLIP + compression_robust + ensemble + hash", "Para sobreviver à recompressão de plataformas"],
        ["Rosto robusto", "Face(disrupt) + face_ensemble + face_freq_attack", "Quando o alvo é reconhecimento facial de verdade"],
        ["Hide Image 2", "Todos os ataques de imagem combinados", "Imagem única que precisa enganar vários detectores"],
    ]
    a_data = [a_header]
    for r in a_rows:
        a_data.append([Paragraph(c, CELULA) for c in r])
    ta = Table(a_data, colWidths=[3.6 * cm, 6.2 * cm, 5.2 * cm])
    ta.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), VERMELHO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA_CLARO]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(ta)
    story.append(p("O maior vilão de consumo é o <b>CLIP</b>, seguido pelos modelos de "
                   "rosto (ResNet50/34) e pelo compression_robust (EOT roda o ataque "
                   "várias vezes).", NOTA))

    story.append(Spacer(1, 0.4 * cm))

    # --- Bloco B: menos GPU ---
    story.append(p("9.2 Usam menos GPU (leves e ainda muito boas)", H2))
    b_header = [
        Paragraph("<b>Combinação</b>", CELULA_HEADER),
        Paragraph("<b>Modelos / funções</b>", CELULA_HEADER),
        Paragraph("<b>Por que funciona bem</b>", CELULA_HEADER),
    ]
    b_rows = [
        ["HV2 (LSB)", "Só operação de bits (NumPy)", "Não usa IA nenhuma; muito rápido e imperceptível"],
        ["HV1 preset vps_cpu", "UAP (1 perturbação reaplicada) + PGD 1 passo", "Feito para servidor sem GPU; ótimo custo-benefício"],
        ["HV3 (OCR + áudio)", "OCR (ResNet18) + áudio NumPy", "Sem YOLO/CLIP/Face; leve e focado em texto/legenda"],
        ["HV4 tiny", "Whisper tiny em CPU", "Ataque de ASR roda em CPU; modelo pequeno"],
        ["Áudio sozinho", "Qualquer modo de audio_perturb (NumPy)", "100% CPU; combined é o padrão equilibrado"],
        ["Ruído de imagem", "Gaussiano / Uniforme / Sal e Pimenta", "Operação simples de pixels; roda em CPU/navegador"],
        ["Metadados", "strip ou spoof (ffmpeg)", "Instantâneo; zero IA"],
    ]
    b_data = [b_header]
    for r in b_rows:
        b_data.append([Paragraph(c, CELULA) for c in r])
    tb = Table(b_data, colWidths=[3.6 * cm, 5.6 * cm, 5.8 * cm])
    tb.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), VERDE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA_CLARO]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tb)

    story.append(Spacer(1, 0.4 * cm))
    story.append(caixa(
        "Regra de ouro",
        "1) SEM GPU e quer eficácia? Use <b>HV1 vps_cpu (UAP)</b> ou <b>HV3</b>.<br/>"
        "2) COM GPU e quer o máximo? <b>HV1 high</b> + CLIP + Face(ensemble) + "
        "compression_robust.<br/>"
        "3) Só precisa mudar o fingerprint sem IA? <b>HV2 (LSB)</b> ou metadados.<br/>"
        "4) Áudio/transcrição? <b>HV4 tiny</b> ou modos de áudio — todos rodam em CPU.<br/>"
        "5) Desligar o <b>CLIP</b> (lambda_clip=0) é o maior ganho de velocidade no HV1.",
        VERDE))

    story.append(Spacer(1, 0.4 * cm))
    story.append(caixa(
        "Lembrete final de honestidade e escopo",
        "Todos os resultados são melhores no cenário <b>white-box</b> (contra os "
        "modelos exatos atacados). Recompressão pesada de plataformas, modelos "
        "desconhecidos e defesas específicas reduzem a eficácia. Use para pesquisa, "
        "testes de robustez e fins educacionais autorizados.",
        LARANJA))

    story.append(Spacer(1, 0.8 * cm))
    story.append(HRFlowable(width="100%", thickness=2, color=AZUL))
    story.append(p("Documento gerado automaticamente a partir do código-fonte · "
                   "Adversarial Video Tool · Uso educacional e de pesquisa em segurança.",
                   ParagraphStyle("rodape", parent=NOTA, alignment=TA_CENTER)))

    doc.build(story)
    return out_path


if __name__ == "__main__":
    path = build()
    print(f"PDF gerado: {path}")
