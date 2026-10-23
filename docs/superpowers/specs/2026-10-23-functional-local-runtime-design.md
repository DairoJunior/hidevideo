# HideVideo: runtime funcional, interface simples e validação honesta

## Objetivo

Entregar uma instalação em que cada recurso oferecido ao usuário realmente execute, produza um arquivo verificável e exponha falhas de forma explícita. A interface comum continua com o visual atual, mas reduz as escolhas a conceitos compreensíveis. A interface administrativa preserva diagnósticos, disponibilidade de modelos e controles de laboratório.

O produto não promete que uma plataforma externa deixará de reconhecer um vídeo. Essa garantia depende de sistemas fora do nosso controle. A garantia do produto é local e mensurável: o processamento selecionado foi executado, o arquivo de saída é válido e os efeitos previstos foram confirmados por validadores locais.

## Princípios obrigatórios

1. Nenhuma falha silenciosa. Se uma etapa solicitada falhar, o resultado informa qual etapa falhou e não a apresenta como aplicada.
2. Nenhuma capacidade fictícia. Modelos ausentes ou runtimes não integrados aparecem apenas para administradores, com estado real missing ou disabled; não aparecem como opção utilizável para o usuário comum.
3. Padrões fortes no servidor. O usuário comum não escolhe detalhes que podem enfraquecer o resultado.
4. Processamento independente de APIs pagas. FFmpeg, Python e modelos locais/abertos são o caminho funcional. Nuvem comercial permanece opcional, nunca obrigatória.
5. Evidência antes de sucesso. O sistema valida contêiner, streams, duração e efeitos aplicados antes de declarar a entrega concluída.

## Experiência do usuário comum

### Fluxo principal

O fluxo comum contém:

- upload de um ou mais vídeos;
- escolha do modo;
- configurações simples permitidas para aquele modo;
- estimativa de tempo que se atualiza com o andamento real;
- botão de processar;
- resultado compacto, com download e eventual aviso de falha parcial.

Cada modo possui Ver mais com uma explicação curta, não técnica e sem promessa de evasão de terceiros.

### HV2

O usuário comum vê apenas:

- variações de vídeo;
- ruído visual;
- perturbação de áudio;
- limpeza/ajuste de metadados;
- estimativa e processamento.

O servidor aplica dct_qim_ecc como perfil robusto. Campos de robustez, LSB, ataques, objetivos de modelo e demais parâmetros de laboratório não são renderizados para o usuário comum e não podem ser enfraquecidos por payload manual. Administradores continuam podendo inspecionar e configurar esses controles.

### HV7 / Hide Audio

O HV7 preserva o vídeo e o áudio principal e recebe um MP3 adicional. A saída é AAC 5.1:

- FL/FR: áudio principal do vídeo, ou silêncio quando ele não existe;
- FC/SL/SR: silêncio;
- LFE: MP3 filtrado para graves, repetido ou cortado na duração do vídeo.

O nível do LFE é um controle contínuo de -48 dB a 0 dB, passo de 1 dB, padrão -18 dB. 0 dB preserva o nível filtrado; valores negativos atenuam. Valores positivos não são permitidos para reduzir risco de clipping. O backend aceita temporariamente os valores legados original e attenuated, convertendo-os para 0 e -18 dB.

A interface explica que a audição/preservação do LFE depende do aparelho, reprodutor, downmix e novas conversões. Não afirma que será inaudível nem que celulares preservarão o canal.

### Modos de imagem

O usuário comum escolhe somente Rápido ou Forte, além do controle de ruído já existente e do botão de processar. Nomes de algoritmos ficam na visão administrativa.

## Execução e filas

O roteamento aceita um modo auto-hospedado controlado por HIDEVIDEO_SELF_HOSTED_PROCESSING=1. Nesse modo, HIDEVIDEO_DISTRIBUTED_WORKERS deve estar desligado, o upload direto para R2 deve estar desligado e o executor embutido do servidor processa arquivos do armazenamento local. A prontidão é verdadeira somente quando FFmpeg, diretórios graváveis e capacidades exigidas pelo modo estão disponíveis. Se esse contrato não for atendido, a inicialização/rota falha explicitamente; não muda silenciosamente para nuvem. A nuvem continua uma opção administrativa separada para capacidade extra.

O lote comum preserva a coordenação sequencial existente para respeitar o limite atual de dois jobs ativos por usuário. O navegador mantém no armazenamento local um manifesto idempotente dos itens ainda não submetidos e retoma após recarregar a página. Cada vídeo recebe as mesmas configurações e de uma a cinco variações; nenhum item é descartado por uma tentativa de enviar dez jobs ao mesmo tempo. Persistência de lotes inteiramente no servidor fica para uma evolução própria, pois exige novo modelo de admissão e migração.

Workers remotos reportam etapa, quadros e percentual pelo endpoint POST /api/internal/runpod/jobs/{job_id}/progress. O payload aceita progress finito entre 0 e 99, message com até 256 caracteres e quadros inteiros não negativos. A credencial opaca existente autentica a requisição; um attempt_id aleatório é persistido antes do despacho, enviado ao worker e precisa coincidir. O banco só aceita avanço monotônico enquanto o job está processing e a tentativa ainda é a atual. O handler envia no máximo uma atualização a cada dois segundos, exceto mudança de etapa ou avanço de pelo menos um ponto. Callbacks tardios recebem conflito. O identificador remoto é persistido assim que o provedor responde.

## Integridade das variações

Efeitos que alteram a velocidade do vídeo alteram o áudio na mesma proporção. Uma variação lenta usa setpts=PTS/0.9 e atempo=0.9; o áudio é recodificado somente quando necessário. Isso impede que o encoder de reproteção seja encerrado antes dos últimos frames.

Falhas do FFmpeg incluem o diagnóstico real do processo. O estado operacional do job permanece completed quando o vídeo-base está válido, para não quebrar o enum e a constraint existentes. O resultado recebe delivery_status=completed quando tudo foi entregue e delivery_status=partial_success quando qualquer variação solicitada ou pacote falhou — inclusive base válida com zero variações válidas. A interface nunca resume partial_success como sucesso completo.

## Áudio e normalização

Perturbações de áudio são aplicadas antes da entrega e depois normalizadas em relação ao sinal de entrada. Para sinal não silencioso (RMS >= 1e-6), o WAV intermediário em float deve ter razão RMS final/original entre 0.95 e 1.05 e pico máximo de 0.98. Para silêncio ou ausência de trilha, não se injeta ruído e o resultado informa not_applied com motivo silence ou audio_missing. O relatório registra RMS e pico antes/depois, além do estado de cada transformação solicitada. Se uma transformação solicitada lançar erro ou produzir saída não decodificável/sem diferença mensurável, a etapa falha explicitamente; não volta para o áudio original marcando sucesso. Métricas do AAC final são informativas porque o codec pode gerar pequeno overshoot.

## Estimativa e progresso

A estimativa considera duração, resolução, perfil robusto, número/tipo de variações e encoder efetivamente disponível. Se a GPU solicitada não estiver disponível, o fallback para CPU é explícito na visão administrativa e a estimativa é recalculada. O usuário comum recebe uma mensagem simples e a etapa atual.

## Critérios de aceitação

- Usuário comum de HV2 recebe dct_qim_ecc, independentemente de campos técnicos enviados manualmente.
- Os controles técnicos do HV2 não existem no HTML entregue a usuários comuns.
- HV7 aceita qualquer nível inteiro entre -48 e 0 dB e o filtro FFmpeg correspondente é verificável.
- Variações lentas mantêm áudio e vídeo sincronizados e concluem a reproteção.
- Progresso remoto avança antes da conclusão.
- Perturbação de áudio produz diferença mensurável sem ganho descontrolado.
- Falhas parciais e indisponibilidades são visíveis e estruturadas.
- Um lote com dez vídeos aplica a mesma configuração a todos, respeita a capacidade ativa e retoma os itens pendentes após recarga do navegador.
- A instalação pode executar sem API paga quando um worker auto-hospedado está pronto.
- Suítes backend/frontend passam e um smoke test gera e inspeciona arquivos HV2 e HV7 reais.

## Fora de escopo

- Garantir o comportamento de Content ID, moderação, reconhecimento ou recomendação de qualquer plataforma externa.
- Declarar que um canal LFE é inaudível em todos os aparelhos.
- Marcar modelos não instalados como prontos.
- Tornar computação gratuita: o software não exige API paga, mas CPU, GPU, energia e hospedagem continuam sendo recursos reais.
