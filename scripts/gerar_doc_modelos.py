"""Gera um PDF explicando os modelos de IA usados na ferramenta.

Uso:
    python scripts/gerar_doc_modelos.py

Saída:
    docs/Modelos_IA_Explicados.pdf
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

# ── Paleta de cores ──────────────────────────────────────────────
AZUL = colors.HexColor("#2563eb")
AZUL_ESCURO = colors.HexColor("#1e3a8a")
LARANJA = colors.HexColor("#fb923c")
VERDE = colors.HexColor("#22c55e")
CINZA = colors.HexColor("#64748b")
CINZA_CLARO = colors.HexColor("#f1f5f9")
VERMELHO = colors.HexColor("#ef4444")
PRETO = colors.HexColor("#0f172a")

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


def build():
    out_dir = Path(__file__).resolve().parent.parent / "docs"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "Modelos_IA_Explicados.pdf"

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        topMargin=2 * cm, bottomMargin=2 * cm,
        leftMargin=2.5 * cm, rightMargin=2.5 * cm,
        title="Modelos de IA - Adversarial Video Tool",
    )

    story = []

    # ── CAPA ──
    story.append(Spacer(1, 1 * cm))
    story.append(p("Modelos de IA da Ferramenta", TITULO))
    story.append(p("Guia simples e completo: o que cada modelo faz, "
                   "quanto pesa, como usamos e as melhores combinações", SUBTITULO))
    story.append(linha())

    story.append(p(
        "Esta ferramenta \"engana\" sistemas de inteligência artificial que "
        "analisam vídeos. Ela adiciona pequenas alterações — invisíveis para o "
        "olho humano — que confundem os modelos de IA (detectores de objetos, "
        "rostos, texto, conteúdo, etc.). Este documento explica cada modelo "
        "usado, de forma direta.", CORPO))

    story.append(caixa(
        "Ideia central em 1 frase",
        "Cada modelo é um \"detector\" diferente. Para enganar um detector, "
        "precisamos rodá-lo e calcular como alterar os pixels para que ele erre. "
        "Quanto mais detectores você ataca ao mesmo tempo, mais lento e pesado fica.",
        VERDE))

    # ── SEÇÃO 1: TABELA RESUMO ──
    story.append(p("1. Visão geral rápida", H1))
    story.append(p("Todos os 7 modelos numa tabela. Use como referência rápida.", CORPO))

    header = [
        Paragraph("<b>Modelo</b>", CELULA_HEADER),
        Paragraph("<b>O que detecta</b>", CELULA_HEADER),
        Paragraph("<b>Arquitetura</b>", CELULA_HEADER),
        Paragraph("<b>Tamanho</b>", CELULA_HEADER),
        Paragraph("<b>Peso*</b>", CELULA_HEADER),
        Paragraph("<b>Precisa GPU?</b>", CELULA_HEADER),
    ]
    rows = [
        ["YOLO", "Objetos (pessoas, carros, animais...)", "YOLOv8n", "6,5 MB", "Leve", "Não (roda em CPU)"],
        ["CLIP", "Cena / significado da imagem", "ViT-B/32", "340 MB", "Pesado", "Recomenda GPU"],
        ["Face", "Rostos e identidade", "ResNet50 (ArcFace)", "98 MB", "Pesado", "Recomenda GPU"],
        ["OCR", "Texto / legendas", "ResNet18 (DBNet)", "45 MB", "Médio", "Não (ok em CPU)"],
        ["NSFW", "Conteúdo adulto", "MobileNetV2", "11 MB", "Muito leve", "Não (ok em CPU)"],
        ["CosFace", "Rosto (variante extra)", "ResNet34", "83 MB", "Pesado", "Recomenda GPU"],
        ["AdaFace", "Rosto (variante leve)", "MobileNetV3", "21 MB", "Leve", "Não (ok em CPU)"],
    ]
    table_data = [header]
    for r in rows:
        table_data.append([Paragraph(c, CELULA) for c in r])

    tabela = Table(table_data, colWidths=[1.9 * cm, 4.0 * cm, 2.9 * cm, 1.6 * cm, 1.7 * cm, 2.9 * cm])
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
    story.append(p("* Peso = quanto consome de memória e processamento da máquina.", NOTA))

    story.append(caixa(
        "O mais pesado de todos: CLIP",
        "O CLIP (340 MB, ~123 milhões de parâmetros) é o campeão de consumo. "
        "Ele entende o \"significado\" da cena inteira, o que exige muito cálculo. "
        "Se a máquina estiver lenta, desligar o CLIP dá o maior ganho de velocidade. "
        "Em segundo lugar vêm os modelos de rosto (ArcFace/CosFace).",
        VERMELHO))

    story.append(PageBreak())

    # ── SEÇÃO 2: DETALHE DE CADA MODELO ──
    story.append(p("2. O que cada modelo faz", H1))

    modelos = [
        ("YOLO — Detector de objetos", AZUL,
         "Encontra e desenha caixas em torno de objetos: pessoas, carros, animais, "
         "objetos do dia a dia (80 tipos ao todo).",
         "Enganamos o YOLO para que ele <b>pare de ver os objetos</b> (supressão) "
         "ou <b>veja a coisa errada</b> (ex.: enxergar um cachorro onde há uma pessoa).",
         "6,5 MB · muito rápido · roda bem até em CPU. É o carro-chefe do modo HV1."),

        ("CLIP — Entende o significado da cena", VERMELHO,
         "Não olha objeto por objeto — ele entende a cena como um todo e compara com "
         "descrições em texto (ex.: \"uma pessoa dançando\", \"um carro na estrada\").",
         "Empurramos a imagem para que o CLIP a associe a um <b>texto alvo falso</b> "
         "(ex.: \"uma sala vazia\"), fazendo a IA descrever a cena de forma errada.",
         "340 MB · o mais pesado · <b>pede GPU</b> para ir rápido. Usado no modo HV1."),

        ("Face — Reconhecimento de rostos", AZUL_ESCURO,
         "Detecta rostos e cria uma \"impressão digital\" de identidade de cada pessoa "
         "(um vetor de 512 números que representa quem é).",
         "Dois modos: <b>Disrupção</b> (a IA não reconhece mais a pessoa) e "
         "<b>Impersonação</b> (a IA acha que é outra pessoa, usando uma foto de "
         "referência). Pode usar 3 modelos juntos (ArcFace + CosFace + AdaFace) para "
         "ser mais robusto.",
         "ArcFace 98 MB + CosFace 83 MB + AdaFace 21 MB · pesado quando usa os 3 · "
         "GPU recomendada. Recurso avançado do HV1."),

        ("OCR — Leitor de texto", LARANJA,
         "Encontra regiões com texto na imagem (legendas, títulos, textos sobrepostos). "
         "É a base de qualquer leitor automático de texto.",
         "Perturbamos os pixels na área do texto para que o leitor de OCR <b>não "
         "consiga ler</b> — mas humanos continuam lendo normalmente.",
         "45 MB · peso médio · roda bem em CPU. É o coração do novo modo HV3."),

        ("NSFW — Detector de conteúdo adulto", VERDE,
         "Classifica a imagem em duas categorias: \"seguro\" ou \"conteúdo adulto\".",
         "Suprimimos a confiança do detector para que conteúdo seja marcado como "
         "<b>\"seguro\"</b> (evasão de moderação de conteúdo).",
         "11 MB · o mais leve de todos · roda tranquilo em CPU. Opcional no HV1."),
    ]

    for titulo, cor, oque, como, peso in modelos:
        story.append(p(titulo, H2))
        story.append(p(f"<b>O que é:</b> {oque}", CORPO))
        story.append(p(f"<b>Como usamos:</b> {como}", CORPO))
        story.append(p(f"<b>Peso e hardware:</b> {peso}", CORPO))
        story.append(linha())

    story.append(PageBreak())

    # ── SEÇÃO 3: COMO USAMOS EM CADA MODO ──
    story.append(p("3. Como os modelos são usados em cada modo", H1))

    story.append(p("HV1 — Perturbação Adversarial (o mais completo)", H2))
    story.append(bullet("<b>Modelos:</b> YOLO + CLIP (padrão). Opcionais: Face, OCR, NSFW."))
    story.append(bullet("<b>Pesos padrão:</b> YOLO 50% + CLIP 50% (equilibrado)."))
    story.append(bullet("<b>Uso:</b> o mais poderoso e o mais pesado. Ideal quando você quer enganar tudo."))

    story.append(p("HV2 — Esteganografia LSB (sem IA)", H2))
    story.append(bullet("<b>Modelos:</b> nenhum modelo de IA pesado."))
    story.append(bullet("<b>Uso:</b> altera bits invisíveis do arquivo. Muito rápido, não precisa de GPU. "
                        "Testado e aprovado no Meta Ads."))

    story.append(p("HV3 — OCR + Áudio (novo, leve e focado)", H2))
    story.append(bullet("<b>Modelos:</b> apenas OCR + perturbação de áudio."))
    story.append(bullet("<b>Pesos padrão:</b> OCR 100% (foco total no texto)."))
    story.append(bullet("<b>Uso:</b> ideal para vídeos com legendas, narração e texto. "
                        "Sem o peso de YOLO/CLIP/Face — roda leve até em CPU."))

    story.append(caixa(
        "Detalhe importante sobre o HV3",
        "Mesmo no HV3, o CLIP e o YOLO são carregados uma vez só para gerar a "
        "análise \"antes/depois\" (comparação de resultados). Mas o <b>ataque em si</b> "
        "só calcula o OCR — por isso ele é bem mais rápido que o HV1.",
        LARANJA))

    story.append(PageBreak())

    # ── SEÇÃO 4: MELHORES COMBINAÇÕES ──
    story.append(p("4. Melhores combinações (efetividade × velocidade × consumo)", H1))
    story.append(p("Escolha a combinação conforme seu objetivo e o hardware disponível.", CORPO))

    combos_header = [
        Paragraph("<b>Objetivo</b>", CELULA_HEADER),
        Paragraph("<b>Modelos a usar</b>", CELULA_HEADER),
        Paragraph("<b>Velocidade</b>", CELULA_HEADER),
        Paragraph("<b>Consumo</b>", CELULA_HEADER),
        Paragraph("<b>Precisa GPU?</b>", CELULA_HEADER),
    ]
    combos = [
        ["Máxima efetividade\n(enganar tudo)", "YOLO + CLIP + Face + OCR (HV1 completo)", "Lenta", "Muito alto", "Sim"],
        ["Equilíbrio bom\n(recomendado)", "YOLO + CLIP (HV1 padrão)", "Média", "Alto", "Ajuda muito"],
        ["Rápido em CPU\n(sem GPU)", "YOLO sozinho, ou HV3 (OCR)", "Rápida", "Baixo", "Não"],
        ["Vídeo com texto\n/legendas", "OCR + Áudio (HV3)", "Rápida", "Baixo", "Não"],
        ["Só mudar o\nfingerprint", "Nenhum (HV2 - LSB)", "Muito rápida", "Mínimo", "Não"],
        ["Esconder pessoas\nespecíficas", "YOLO + Face (impersonação)", "Média/Lenta", "Alto", "Sim"],
        ["Fugir de moderação\nde conteúdo", "NSFW + YOLO", "Rápida", "Baixo", "Não"],
    ]
    combo_data = [combos_header]
    for r in combos:
        combo_data.append([Paragraph(c.replace("\n", "<br/>"), CELULA) for c in r])

    tcombo = Table(combo_data, colWidths=[3.0 * cm, 4.6 * cm, 2.3 * cm, 2.0 * cm, 2.1 * cm])
    tcombo.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL_ESCURO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA_CLARO]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tcombo)

    story.append(Spacer(1, 0.4 * cm))
    story.append(caixa(
        "Regra de ouro para performance",
        "1) Quer VELOCIDADE? Use HV2 (LSB) ou HV3 (OCR). Nenhum precisa de GPU.<br/>"
        "2) Quer EFETIVIDADE máxima? Use HV1 com YOLO + CLIP + Face — mas tenha GPU.<br/>"
        "3) SEM GPU e precisa de HV1? Use o preset \"Normal (CPU)\", que ativa o modo "
        "UAP (calcula a perturbação em poucos quadros e reaplica em todos = muito "
        "mais rápido).<br/>"
        "4) O maior vilão de performance é o CLIP. Desligá-lo (peso 0) acelera bastante.",
        VERDE))

    story.append(PageBreak())

    # ── SEÇÃO 5: GPU vs CPU ──
    story.append(p("5. Quem precisa de GPU e quem não precisa", H1))

    story.append(p("Roda tranquilo em CPU (não precisa de GPU):", H2))
    story.append(bullet("<b>YOLO</b> — muito otimizado, rápido mesmo sem GPU."))
    story.append(bullet("<b>OCR</b> — modelo pequeno (ResNet18)."))
    story.append(bullet("<b>NSFW</b> — modelo minúsculo (MobileNetV2)."))
    story.append(bullet("<b>AdaFace</b> — variante leve de rosto (MobileNetV3)."))
    story.append(bullet("<b>HV2 (LSB)</b> — nem usa IA, é operação de bits."))

    story.append(p("Recomenda GPU (fica lento na CPU):", H2))
    story.append(bullet("<b>CLIP</b> — o mais pesado; na CPU pode ficar bem devagar."))
    story.append(bullet("<b>Face (ArcFace/CosFace)</b> — ResNet50/34 são grandes."))
    story.append(bullet("<b>HV1 completo</b> — quando junta vários modelos ao mesmo tempo."))

    story.append(caixa(
        "Este projeto e a GPU da Apple (MPS)",
        "O sistema detecta automaticamente a GPU. Em Macs com chip Apple Silicon "
        "(M1/M2/M3...), ele usa a aceleração <b>MPS</b>. Em outros casos, usa CPU. "
        "Você não precisa configurar nada — ele escolhe sozinho o melhor disponível.",
        AZUL))

    story.append(Spacer(1, 0.3 * cm))
    story.append(p("6. Resumo final em 5 pontos", H1))
    story.append(bullet("<b>Mais pesado:</b> CLIP (340 MB). Depois, os modelos de rosto."))
    story.append(bullet("<b>Mais leves:</b> NSFW (11 MB), YOLO (6,5 MB) e OCR (45 MB)."))
    story.append(bullet("<b>Sem GPU?</b> Prefira HV3 (OCR), HV2 (LSB) ou YOLO sozinho."))
    story.append(bullet("<b>Com GPU e quer o máximo?</b> HV1 com YOLO + CLIP + Face."))
    story.append(bullet("<b>Truque de velocidade:</b> preset \"Normal (CPU)\" usa UAP e "
                        "acelera muito o HV1."))

    story.append(Spacer(1, 0.8 * cm))
    story.append(HRFlowable(width="100%", thickness=2, color=AZUL))
    story.append(p("Documento gerado automaticamente · Adversarial Video Tool · "
                   "Uso educacional e de pesquisa em segurança.",
                   ParagraphStyle("rodape", parent=NOTA, alignment=TA_CENTER)))

    doc.build(story)
    return out_path


if __name__ == "__main__":
    path = build()
    print(f"PDF gerado: {path}")
