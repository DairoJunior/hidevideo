"""Gera um relatório técnico (PDF) do módulo HV4 — ataque adversarial à ASR.

Documento de ESTUDO: descreve como o HV4 foi definido e como funcionaria de
ponta a ponta (arquitetura, algoritmo, parâmetros, fluxo no backend) e registra
com honestidade as limitações da abordagem (white-box vs. caixa-preta real).

Uso:
    python scripts/gerar_doc_hv4.py

Saída:
    docs/HV4_Relatorio_Tecnico.pdf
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
MONO_BG = colors.HexColor("#0f172a")

# ── Estilos ──────────────────────────────────────────────────────
styles = getSampleStyleSheet()

TITULO = ParagraphStyle(
    "TituloDoc", parent=styles["Title"], fontSize=25, textColor=AZUL_ESCURO,
    spaceAfter=6, leading=29,
)
SUBTITULO = ParagraphStyle(
    "SubtituloDoc", parent=styles["Normal"], fontSize=12.5, textColor=CINZA,
    alignment=TA_CENTER, spaceAfter=20,
)
H1 = ParagraphStyle(
    "H1", parent=styles["Heading1"], fontSize=17, textColor=AZUL,
    spaceBefore=18, spaceAfter=8, leading=21,
)
H2 = ParagraphStyle(
    "H2", parent=styles["Heading2"], fontSize=13.5, textColor=AZUL_ESCURO,
    spaceBefore=12, spaceAfter=6, leading=17,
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
    "Code", parent=styles["Code"], fontSize=8.5, textColor=colors.white,
    leading=12, leftIndent=4,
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


def code_block(linhas):
    """Bloco de código com fundo escuro."""
    body = "<br/>".join(l.replace(" ", "&nbsp;") for l in linhas)
    data = [[Paragraph(body, CODE)]]
    t = Table(data, colWidths=[16 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), MONO_BG),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    return t


def build():
    out_dir = Path(__file__).resolve().parent.parent / "docs"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "HV4_Relatorio_Tecnico.pdf"

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        topMargin=2 * cm, bottomMargin=2 * cm,
        leftMargin=2.5 * cm, rightMargin=2.5 * cm,
        title="HV4 — Relatório Técnico (Ataque Adversarial à ASR)",
    )

    story = []

    # ── CAPA ──
    story.append(Spacer(1, 0.6 * cm))
    story.append(p("HV4 — Ataque Adversarial à ASR", TITULO))
    story.append(p("Relatório técnico de estudo: como o módulo foi definido, "
                   "como funcionaria de ponta a ponta e quais são seus limites reais",
                   SUBTITULO))
    story.append(linha())

    story.append(p(
        "O <b>HV4 (\"Hide Video 4\")</b> é um ataque adversarial <b>direcionado</b> "
        "contra o modelo de reconhecimento de fala <b>Whisper</b> (OpenAI). A ideia: "
        "pega-se o áudio de um vídeo (que uma pessoa ouve como um \"Texto A\") e "
        "adiciona-se uma perturbação pequena e quase inaudível de forma que, ao "
        "transcrever esse áudio, o Whisper produza um <b>\"Texto B\"</b> escolhido — "
        "enquanto o ouvido humano continua percebendo o Texto A.", CORPO))

    story.append(caixa(
        "Natureza do documento",
        "Este é um relatório de <b>estudo e análise técnica</b>. Ele descreve o "
        "algoritmo, os parâmetros e o fluxo de dados do HV4 como referência de "
        "pesquisa. A Seção 7 é a mais importante: registra, sem rodeios, por que "
        "um ataque white-box contra o Whisper <b>não</b> garante evasão de "
        "moderadores reais (que são caixa-preta).",
        AZUL))

    # ── 1. CONCEITO ──
    story.append(p("1. O conceito em uma frase", H1))
    story.append(p(
        "Um <b>ataque adversarial direcionado</b> otimiza um ruído δ (delta) somado "
        "à onda de áudio, minimizando a \"surpresa\" do modelo diante do Texto B. "
        "Matematicamente, procuramos o menor δ (limitado por um orçamento ε) que "
        "faça o Whisper atribuir alta probabilidade à sequência de tokens do "
        "Texto B.", CORPO))

    story.append(p("É a família de ataques de Carlini &amp; Wagner (2018) para áudio, "
                   "adaptada à arquitetura encoder–decoder do Whisper.", CORPO))

    story.append(caixa(
        "Por que \"direcionado\"",
        "Um ataque <b>não</b>-direcionado só quer que o modelo erre (qualquer saída "
        "diferente). Um ataque <b>direcionado</b> exige uma saída específica — o "
        "Texto B exato. É muito mais difícil, e é o que o HV4 tenta fazer.",
        LARANJA))

    # ── 2. ARQUITETURA ──
    story.append(p("2. Arquitetura e componentes", H1))
    story.append(p("O módulo tem duas camadas: o <b>núcleo do ataque</b> e a "
                   "<b>orquestração de vídeo</b>.", CORPO))

    story.append(p("2.1 Núcleo — backend/audio/asr_attack.py", H2))
    story.append(bullet("<b>_build_target_tokens()</b> — constrói a sequência de tokens "
                        "alvo: prefixo SOT do Whisper + tokens do Texto B + token EOT."))
    story.append(bullet("<b>run_asr_attack()</b> — o otimizador em si (PGD com Adam). "
                        "Recebe o áudio e o Texto B, devolve o áudio perturbado."))
    story.append(bullet("<b>transcribe()</b> — utilitário para transcrever um array de "
                        "áudio e checar o resultado."))
    story.append(bullet("<b>attack_video_audio()</b> — orquestra o fim-a-fim: extrai "
                        "áudio, ataca em janelas de 30s, remuxa no vídeo."))

    story.append(p("2.2 Integração no pipeline web", H2))
    story.append(bullet("<b>routes_process.py</b> — expõe os campos do HV4 na API "
                        "(hv4_target_text, hv4_language, hv4_model, hv4_epsilon, hv4_steps) "
                        "com validação Pydantic."))
    story.append(bullet("<b>orchestrator.py → _run_hv4_pipeline()</b> — quando o modo é "
                        "\"hide_video_4\", chama attack_video_audio(verify=True) e devolve "
                        "as métricas de verificação."))

    story.append(PageBreak())

    # ── 3. ALGORITMO ──
    story.append(p("3. O algoritmo passo a passo", H1))
    story.append(p("O laço central de run_asr_attack() executa, a cada iteração:", CORPO))

    story.append(p("Passo 1 — Aplicar a perturbação atual", H2))
    story.append(p("Soma δ ao áudio limpo e mantém o resultado no intervalo válido "
                   "[-1, 1]:", CORPO))
    story.append(code_block([
        "adv = clamp(x + delta, -1.0, 1.0)",
    ]))

    story.append(p("Passo 2 — Espectrograma log-mel diferenciável", H2))
    story.append(p("O áudio é convertido no espectrograma log-mel <b>em PyTorch</b>, para "
                   "que o gradiente possa \"voltar\" até a onda. Trunca-se na janela de "
                   "30s que o Whisper espera (N_FRAMES = 3000):", CORPO))
    story.append(code_block([
        "mel = log_mel_spectrogram(adv, n_mels, padding=N_SAMPLES)",
        "mel = mel[:, :N_FRAMES].unsqueeze(0)",
    ]))

    story.append(p("Passo 3 — Forward pass (encoder + decoder)", H2))
    story.append(p("O encoder do Whisper transforma o mel em features; o decoder, com "
                   "<b>teacher forcing</b> (recebe os tokens do Texto B deslocados), "
                   "produz os logits de cada posição:", CORPO))
    story.append(code_block([
        "audio_features = model.encoder(mel)",
        "logits = model.decoder(dec_input, audio_features)",
    ]))

    story.append(p("Passo 4 — Perda e retropropagação", H2))
    story.append(p("A perda é a entropia cruzada entre os logits e os tokens-alvo. "
                   "Baixá-la = aproximar a transcrição do Texto B. O gradiente flui até δ:",
                   CORPO))
    story.append(code_block([
        "loss = cross_entropy(logits, labels)",
        "loss.backward()",
        "optimizer.step()   # Adam atualiza delta",
    ]))

    story.append(p("Passo 5 — Projeção no orçamento ε (L-infinito)", H2))
    story.append(p("Depois de cada passo, δ é \"recortado\" para nunca ultrapassar ε em "
                   "nenhuma amostra. É isso que mantém o ruído baixo/inaudível:", CORPO))
    story.append(code_block([
        "with no_grad():",
        "    delta.clamp_(-epsilon, epsilon)",
    ]))

    story.append(caixa(
        "Best-so-far",
        "A cada passo, se a perda melhora, guarda-se o melhor áudio adversarial. Ao "
        "final, devolve-se esse melhor resultado — não necessariamente o da última "
        "iteração.",
        VERDE))

    story.append(PageBreak())

    # ── 4. FLUXO FIM-A-FIM ──
    story.append(p("4. Fluxo fim-a-fim (attack_video_audio)", H1))
    story.append(p("Como um vídeo inteiro é processado, do arquivo de entrada ao de saída:",
                   CORPO))
    story.append(bullet("<b>1.</b> Carrega o Whisper na CPU e monta o tokenizer do idioma."))
    story.append(bullet("<b>2.</b> Extrai o áudio via ffmpeg em 16 kHz mono (formato do "
                        "Whisper)."))
    story.append(bullet("<b>3.</b> Divide o áudio em <b>janelas de 30 s</b> (limite de "
                        "contexto do Whisper). Trechos menores que 1 s são ignorados."))
    story.append(bullet("<b>4.</b> Para cada janela, roda run_asr_attack() em direção ao "
                        "Texto B e substitui a janela pelo áudio adversarial."))
    story.append(bullet("<b>5.</b> Grava o áudio perturbado em WAV e o remuxa sobre o "
                        "vídeo original (os quadros de vídeo <b>não</b> são tocados)."))
    story.append(bullet("<b>6.</b> Se verify=True, re-transcreve original e adversarial e "
                        "calcula SNR e L-infinito."))
    story.append(bullet("<b>7.</b> (No pipeline) processamento opcional de metadados "
                        "(strip/spoof), como nos outros modos."))

    story.append(caixa(
        "O vídeo sai igual aos olhos — a mudança é só no áudio",
        "Nenhum pixel é alterado. Só a trilha de áudio recebe o ruído δ. Por isso o "
        "HV4 é conceitualmente distinto do HV1 (que ataca a imagem).",
        AZUL))

    # ── 5. PARÂMETROS ──
    story.append(p("5. Parâmetros e o que cada um controla", H1))

    ph = [
        Paragraph("<b>Parâmetro</b>", CELULA_HEADER),
        Paragraph("<b>Padrão</b>", CELULA_HEADER),
        Paragraph("<b>Faixa</b>", CELULA_HEADER),
        Paragraph("<b>O que faz</b>", CELULA_HEADER),
    ]
    prows = [
        ["hv4_target_text", "(obrigatório)", "—", "O Texto B que a ASR deve transcrever."],
        ["hv4_model", "tiny", "tiny/base/small", "Modelo Whisper atacado. Maior = mais lento."],
        ["hv4_language", "pt", "código 2 letras", "Idioma para montar os tokens-alvo."],
        ["hv4_epsilon", "0.01", "0.003 – 0.05", "Orçamento L-inf. Menor = mais inaudível, mais difícil."],
        ["hv4_steps", "150", "20 – 500", "Iterações por janela. Mais = melhor convergência, mais lento."],
        ["lr", "0.002", "—", "Tamanho do passo do Adam."],
    ]
    pdata = [ph]
    for r in prows:
        pdata.append([Paragraph(c, CELULA) for c in r])
    tp = Table(pdata, colWidths=[3.1 * cm, 2.2 * cm, 2.7 * cm, 7.0 * cm])
    tp.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA_CLARO]),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tp)

    story.append(caixa(
        "O trade-off central: ε (inaudibilidade × sucesso)",
        "ε pequeno mantém o ruído baixo (mais imperceptível), mas dá menos \"espaço\" "
        "para enganar o modelo — o ataque falha mais. ε grande converge melhor, mas o "
        "ruído fica audível (chiado). Todo o valor prático depende desse equilíbrio.",
        LARANJA))

    story.append(PageBreak())

    # ── 6. MÉTRICAS ──
    story.append(p("6. Como medir se \"funcionou\"", H1))
    story.append(p("Com verify=True, o módulo devolve quatro medidas objetivas:", CORPO))
    story.append(bullet("<b>original_transcript</b> — o que o Whisper ouve no áudio limpo "
                        "(deveria ser o Texto A)."))
    story.append(bullet("<b>adversarial_transcript</b> — o que ele ouve no áudio atacado. "
                        "Sucesso = igual ao Texto B."))
    story.append(bullet("<b>snr_db</b> — relação sinal/ruído em dB. <b>Maior = mais "
                        "silencioso</b> (perturbação menos perceptível)."))
    story.append(bullet("<b>linf</b> — a maior amplitude do δ. Deve ficar ≤ ε."))

    story.append(caixa(
        "O que torna um resultado \"bom\"",
        "Um bom resultado tem, ao mesmo tempo: (1) adversarial_transcript ≈ Texto B, "
        "e (2) SNR alto (ruído baixo). Conseguir o Texto B com um chiado audível não "
        "é um ataque \"furtivo\" — é só ruído.",
        VERDE))

    # ── 7. LIMITAÇÕES (a seção mais importante) ──
    story.append(p("7. Limitações honestas (leia com atenção)", H1))

    story.append(p("7.1 White-box vs. caixa-preta", H2))
    story.append(p(
        "O HV4 é um ataque <b>white-box</b>: ele precisa dos gradientes internos do "
        "modelo. Isso só é possível porque o Whisper é aberto. Moderadores reais de "
        "plataformas são <b>caixa-preta</b>: não sabemos a arquitetura, os pesos, o "
        "pré-processamento nem se usam Whisper. A perturbação otimizada para <i>este</i> "
        "Whisper específico <b>não</b> transfere de forma confiável para outro sistema.",
        CORPO))

    story.append(p("7.2 Fragilidade a transformações", H2))
    story.append(bullet("<b>Recompressão de áudio</b> (AAC/Opus na plataforma) altera as "
                        "amostras e costuma destruir δ."))
    story.append(bullet("<b>Reamostragem</b> para outra taxa muda o espectrograma."))
    story.append(bullet("<b>Versão/tamanho do modelo</b>: um δ contra o \"tiny\" não vale "
                        "contra o \"large\" — nem contra outra versão do \"tiny\"."))
    story.append(bullet("<b>Normalização/denoise</b> no pré-processamento do alvo pode "
                        "remover a perturbação."))

    story.append(p("7.3 Consequência prática", H2))
    story.append(p(
        "Portanto, o HV4 é válido como <b>experimento controlado</b> — \"consigo forçar "
        "o Whisper-tiny a transcrever o Texto B com SNR X?\" — mas <b>não</b> é uma "
        "garantia de evasão de moderação no mundo real. Qualquer conclusão sobre "
        "\"passar em plataformas\" seria uma extrapolação sem base experimental.",
        CORPO))

    story.append(caixa(
        "Recomendação de pesquisa",
        "Para gerar dados reais, o próximo passo científico não é uma interface de "
        "produção, e sim um <b>protocolo de medição</b>: varrer ε × steps, medir taxa "
        "de sucesso e SNR, e testar robustez re-transcrevendo o áudio <b>após</b> "
        "recompressão. Isso mede a força e os limites do ataque de forma reprodutível.",
        AZUL))

    story.append(PageBreak())

    # ── 8. RESUMO ──
    story.append(p("8. Resumo em 6 pontos", H1))
    story.append(bullet("<b>O que é:</b> ataque adversarial direcionado à ASR Whisper "
                        "(estilo Carlini &amp; Wagner)."))
    story.append(bullet("<b>Como:</b> otimiza um ruído δ via PGD/Adam, limitado por ε "
                        "(L-inf), usando entropia cruzada contra os tokens do Texto B."))
    story.append(bullet("<b>Onde age:</b> só no áudio; os quadros de vídeo ficam intactos; "
                        "processa em janelas de 30 s."))
    story.append(bullet("<b>Parâmetro-chave:</b> ε — equilíbrio entre inaudibilidade e "
                        "sucesso do ataque."))
    story.append(bullet("<b>Como medir:</b> transcrição original/adversarial, SNR (dB) e "
                        "L-infinito."))
    story.append(bullet("<b>Limite central:</b> é white-box contra o Whisper; <b>não</b> "
                        "transfere de forma confiável para moderadores caixa-preta reais."))

    story.append(Spacer(1, 0.8 * cm))
    story.append(HRFlowable(width="100%", thickness=2, color=AZUL))
    story.append(p("Relatório técnico de estudo · Adversarial Video Tool · "
                   "Uso educacional e de pesquisa em segurança adversarial.",
                   ParagraphStyle("rodape", parent=NOTA, alignment=TA_CENTER)))

    doc.build(story)
    return out_path


if __name__ == "__main__":
    path = build()
    print(f"PDF gerado: {path}")
