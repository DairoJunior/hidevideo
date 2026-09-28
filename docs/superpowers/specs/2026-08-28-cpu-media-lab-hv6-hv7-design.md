# Laboratório CPU de mídia — HV6 e HV7

Data: 2026-08-28

## Objetivo

Transformar o HideVideo em um laboratório local de robustez e compatibilidade de mídia, sem dependência de GPU e sem alegações sobre plataformas externas. O Hide Video 6 processará vídeo e áudio em CPU. O Hide Video 7 processará somente áudio, aceitando tanto arquivos de áudio quanto a faixa sonora de um vídeo. Ambos compartilharão controles de ruído, metadados, validação e relatórios observáveis.

O produto deverá descrever resultados medidos no próprio arquivo e nos dispositivos testados. Textos como “aprovado”, “engana”, “evita detecção” ou referências a Meta, TikTok e Google não farão parte do fluxo operacional.

## Estado atual constatado

- Não existe símbolo, módulo ou perfil chamado `BGRD` no repositório.
- `strip` remove metadados de contêiner e streams com FFmpeg.
- `spoof` cria atualmente perfis aleatórios contendo dispositivo, localização, data e encoder. A lista já inclui iPhones, mas sua nomenclatura sugere autenticidade e precisa ser substituída por uma simulação explícita.
- O HV6 possui contrato próprio para estratégia visual, intensidade, áudio e metadados, além de reconstrução streaming.
- A política de execução do HV6 ainda exige acelerador e 8 GiB de VRAM, embora o novo objetivo seja CPU.
- Não existe HV7.
- O mecanismo de áudio compartilhado oferece ruído, jitter, mascaramento psicoacústico, microvariação de pitch, formantes, notch espectral e resposta de ambiente.
- O worker atual reivindica qualquer próximo job e configura `CUDA_VISIBLE_DEVICES`, sem separar filas por capacidade.

## Limites do produto

O sistema é um laboratório de transformação e medição. Ele não promete comportamento em serviços externos e não representa metadados simulados como prova de origem.

O laboratório multicanal não criará um canal oculto com a promessa de que uma pessoa ouve uma mensagem e um analisador ouve outra. Downmix, codec, normalização, player e hardware tornam essa promessa indeterminística. Em vez disso, o sistema criará faixas A/B explicitamente identificadas, permitirá selecionar o mapa de canais e produzirá um relatório que registra quais faixas foram gravadas, como foram codificadas e quais testes de reprodução foram confirmados.

## Arquitetura escolhida

### Registro central de transformações de áudio

Um registro único descreverá cada transformação de áudio por identificador estável, nome técnico para administrador, nome amigável para usuário, requisito de CPU, canais suportados e faixa válida de intensidade. HV6 e HV7 usarão esse registro, evitando cópias divergentes de listas e validações.

As transformações existentes serão preservadas e auditadas quanto a clipping, mudança de duração, tratamento estéreo e determinismo por seed. Perfis simples serão combinações fechadas resolvidas pelo servidor:

- Suave: alterações mínimas, priorizando fidelidade.
- Equilibrado: combinação moderada e padrão.
- Completo: cadeia mais ampla, com aviso de maior custo e maior chance de artefatos.
- Personalizado: disponível para administrador, expondo nomes técnicos e intensidades.

### Hide Video 6 — CPU vídeo + áudio

O HV6 será declarado como CPU-only em seu contrato de execução. O pipeline continuará lendo e escrevendo por arquivo, processando frames de forma streaming e mantendo memória limitada.

Etapas:

1. Inspecionar contêiner, streams, duração, resolução, canais e metadados.
2. Aplicar a transformação visual configurada em CPU.
3. Usar detecção facial OpenCV em CPU quando disponível.
4. Quando o detector facial estiver ausente ou falhar, aplicar fallback global documentado em vez de interromper silenciosamente.
5. Aplicar a cadeia de áudio escolhida, caso exista faixa sonora.
6. Processar metadados conforme o perfil selecionado.
7. Validar decodificação, duração, streams, canais e arquivo não vazio.
8. Persistir diagnóstico de cada etapa e informar qualquer fallback.

O HV6 não exigirá CUDA, MPS ou VRAM. Sua política local usará apenas memória, espaço temporário e FFmpeg. A interface exibirá “CPU — sem GPU”.

### Hide Video 7 — CPU somente áudio

O HV7 será um módulo independente, e não uma variação escondida do HV6. Ele aceitará:

- WAV e formatos de áudio suportados pelo FFmpeg.
- Vídeo com áudio, preservando o stream visual sem transformações de imagem.

Etapas:

1. Inspecionar codec, taxa de amostragem, canais e duração.
2. Extrair ou decodificar áudio para formato de trabalho limitado por arquivo.
3. Aplicar o perfil de áudio selecionado usando o registro central.
4. Opcionalmente construir uma saída A/B multicanal explícita.
5. Remuxar o áudio no contêiner de origem quando a entrada for vídeo.
6. Processar metadados conforme o perfil selecionado.
7. Validar duração, canais, clipping, presença de stream e decodificação.

O HV7 não executará detector facial, OCR, modelos de imagem ou transformações de frames.

### Laboratório A/B multicanal

O modo A/B será uma ferramenta observável de compatibilidade:

- A faixa A será sempre identificada como original ou referência.
- A faixa B será sempre identificada como transformada ou alternativa.
- O usuário escolherá estéreo paralelo, canais discretos ou duas faixas de áudio, apenas quando o contêiner suportar a opção.
- O sistema exibirá um aviso de que players podem fazer downmix ou selecionar somente a primeira faixa.
- O resultado incluirá um manifesto JSON com layout, codecs, labels, seed e checksums.
- A interface permitirá registrar manualmente o resultado observado em macOS, Windows, iPhone e outro dispositivo, sem inferir sucesso automaticamente.

### Metadados e perfis de dispositivo

Os termos públicos serão:

- Preservar informações.
- Remover informações.
- Perfil iPhone simulado.
- Perfil de celular simulado.

Internamente, os identificadores serão `preserve`, `strip`, `simulate_iphone` e `simulate_mobile`. O antigo `spoof` será aceito apenas como alias de compatibilidade durante a migração.

Cada perfil simulado será coerente por arquivo e randômico entre arquivos. A seed poderá ser persistida para reprodutibilidade. O perfil iPhone escolherá somente modelos Apple compatíveis com o contêiner QuickTime. O perfil móvel poderá escolher Apple, Samsung, Pixel ou Xiaomi.

Por segurança e honestidade do laboratório:

- GPS será desativado por padrão nos perfis simulados.
- Quando o usuário habilitar localização sintética, o relatório marcará explicitamente o valor como simulado.
- O manifesto de resultado sempre conterá `metadata_profile_origin: simulated`.
- A interface nunca usará “gravado por iPhone”; usará “perfil iPhone simulado”.

### Workers e filas por capacidade

O repositório de jobs ganhará uma seleção por capacidade do módulo. Os workers serão configurados por allowlist:

- `cpu-video`: HV2 e HV6.
- `cpu-audio`: HV7.
- `model-lab`: módulos que dependem de modelos pesados.

Cada worker processará um job por vez. Workers distintos poderão trabalhar em paralelo, mas nunca reivindicarão o mesmo job. Lease, heartbeat, checksum e upload por arquivo continuarão obrigatórios.

O worker CPU não configurará GPU e não bloqueará por ausência de modelos que não usa. A decisão de rota persistirá `worker_class`, versão da política e justificativa.

### Frontend legado

O frontend estático servido pelo FastAPI continuará como única interface operacional.

O card do HV6 será atualizado para explicar “vídeo + áudio em CPU”. O HV7 ganhará card próprio “somente áudio em CPU”. Ambos terão:

- Perfil Suave, Equilibrado, Completo e Personalizado.
- Controles de áudio compartilhados.
- Controles de metadados com nomenclatura de simulação.
- Estimativa de tempo específica para CPU.
- Resumo antes de iniciar.
- Diagnóstico e validação após concluir.

Usuários comuns verão nomes de resultado. Administradores poderão expandir detalhes técnicos, métodos, seed e mapa de canais. O front não mencionará plataformas externas.

Para evitar que `app.js` volte a concentrar todas as regras, HV6, HV7, áudio, metadados e relatório terão módulos JavaScript separados com contratos testáveis.

## Contratos de API

O HV6 manterá `hide_mode: hide_video_6`, mas seu contrato será versionado e migrará os campos de metadados para o novo vocabulário.

O HV7 usará `hide_mode: hide_video_7` e aceitará somente:

- Identificador do arquivo.
- Perfil e intensidade de áudio.
- Lista fechada de transformações quando o modo for personalizado.
- Seed opcional.
- Configuração A/B explícita.
- Perfil de metadados.
- Decisão de execução.

Campos visuais enviados ao HV7 serão rejeitados. Campos desconhecidos continuarão falhando de forma fechada.

## Relatórios e observabilidade

Cada resultado registrará:

- Módulo e versão do contrato.
- Classe do worker e indicação CPU-only.
- Configuração resolvida, seed e fallbacks.
- Informações de entrada e saída via ffprobe.
- Duração, tamanho, codec, taxa de amostragem e canais.
- Perfil de metadados e origem simulada quando aplicável.
- Transformações realmente executadas e as que foram ignoradas.
- Validações aprovadas e falhas.

Mensagens de erro não exporão caminhos internos, credenciais ou detalhes de infraestrutura ao usuário comum. O administrador terá um código de diagnóstico correlacionável com logs.

## Migração de linguagem

Será feita uma busca completa no código operacional, templates, JavaScript, tooltips, presets e documentação apresentada no produto. Referências específicas a plataformas e afirmações de evasão serão removidas ou substituídas por linguagem de laboratório local.

Documentos históricos de pesquisa poderão permanecer arquivados, desde que não sejam usados como instruções atuais do produto.

## Testes e critérios de aceitação

### Backend

- HV6 é roteado localmente sem acelerador ou VRAM.
- HV7 rejeita campos visuais e funciona sem GPU.
- Perfis de áudio resolvem para uma cadeia determinística com seed.
- Processamento mantém duração positiva, arquivo decodificável e streams esperados.
- Áudio estéreo e multicanal preserva ou declara corretamente o layout.
- Perfil iPhone simulado usa somente dispositivos Apple e é marcado como simulado.
- Alias legado `spoof` migra sem alterar registros históricos.
- Workers reivindicam somente módulos compatíveis e não duplicam jobs.

### Frontend

- HV6 e HV7 aparecem conforme permissões.
- CPU-only e ausência de garantia externa ficam visíveis.
- Perfis simples geram requests corretos.
- Nomes técnicos aparecem apenas para administrador.
- Estimativas reagem a duração, resolução, canais e perfil.
- Não existem textos operacionais citando plataformas ou aprovação externa.

### Integração

- Vídeo com áudio, vídeo sem áudio, WAV mono, WAV estéreo e arquivo multicanal são processados.
- Resultados são validados com ffprobe.
- O relatório A/B corresponde aos streams realmente gerados.
- O backend local inicia com o frontend legado e serve os assets versionados.
- A suíte completa, testes JavaScript, verificação de dependências e build Docker passam.

## Estratégia de entrega

A implementação será dividida em quatro incrementos verificáveis:

1. Vocabulário neutro, metadados simulados e registro central de áudio.
2. Migração do HV6 para CPU e atualização do frontend.
3. HV7 áudio-only e laboratório A/B.
4. Workers por capacidade, integração completa e auditoria final.

Nenhum incremento será publicado online sem passar pela suíte completa e por uma verificação local real. Commit, push e implantação online serão tratados separadamente das alterações locais.
