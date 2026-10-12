# Worker GPU de vídeo em host separado

A Contabo permanece como API/control plane, fila PostgreSQL e entrega via R2. Um host NVIDIA separado executa somente HV2/HV7 com a classe `gpu-video`. Não é necessário alterar billing, criar contas ou substituir o worker CPU.

Este runbook descreve o **runner persistente em host separado**, não o handler
RunPod Serverless. Na nuvem, HV2/HV7 também usam `gpu-video`, mas a transferência
é pela bridge HMAC da Contabo com credencial por job: não copie as credenciais
PostgreSQL/R2 abaixo nem `RUNPOD_BRIDGE_SIGNING_SECRET` para o endpoint. Configure
`RUNPOD_BRIDGE_URL` e a chave global somente na Contabo. Consulte
[RunPod Serverless](deployment/RUNPOD_SERVERLESS.md).

1. Instale a mesma revisão do app e suas dependências no host GPU. Disponibilize driver/runtime NVIDIA/CUDA e FFmpeg/ffprobe com NVENC. Em container, exponha o dispositivo NVIDIA e suas bibliotecas de encode. `nvidia-smi` e `ffmpeg -hide_banner -encoders` ajudam no diagnóstico; a presença de `h264_nvenc` na lista sozinha não comprova que o dispositivo funciona.
2. Configure pelo mecanismo privado de segredos do host o mesmo `DATABASE_URL`, `R2_ENDPOINT_URL`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` e `R2_REGION` usados pelo control plane. O worker exige `DATABASE_URL` para iniciar. Para PostgreSQL remoto, configure TLS verificado com `sslmode=verify-full` na URL (ou `PGSSLMODE=verify-full`) e `PGSSLROOTCERT` apontando para o arquivo da CA confiável, acessível dentro do host/container do worker. Use acesso restrito e conectividade de saída ao banco/R2. Não publique valores em logs nem copie segredos para a documentação. Banco e objetos são compartilhados; disco temporário e memória não são.
3. Use `WORKER_CLASS=gpu-video` e `HIDEVIDEO_GPU_ACCELERATION=1` como intenção de configuração; o runner configura a flag pela classe selecionada. Inicie com ID único:

   ```sh
   python -m backend.workers.cli --worker-id gpu-video-01 --worker-class gpu-video --device-index 0
   ```

   No processamento-base, HV2/HV7 não dependem de manifesto ou prontidão de modelos.
   A classe `gpu-video` usa FFmpeg/OpenCV para mídia. Selecionar OCR/face/ensemble muda esse contrato: os pesos
   treinados e a verificação/prontidão da release no executor passam a ser
   necessários. A disponibilidade de NVENC é verificada pelo caminho de encode,
   com fallback CPU; isso não transforma `gpu-video` em `model-lab`.
4. Para HV7, prefira `gpu-video` e mantenha o worker CPU na Contabo como fallback, com ID distinto e `--worker-class cpu-video`. Ele continua apto a HV2/HV7 sem GPU. `cpu-audio` tem allowlist vazia e não reivindica HV7. As classes disputam leases compatíveis; a preferência operacional não garante prioridade ao host GPU na fila. Cada worker executa um job leased por vez.
5. Submeta mídia autorizada de teste para HV2 e HV7 e confira download/reprodução, validação, `worker_class` e `video_encoder` nos resultados. `gpu-video` não prova aceleração: `h264_nvenc` indica o encode escolhido, `libx264` indica fallback CPU. Cópias de streams não fazem novo encode. No HV7, preserve o vídeo base no mux final (`-c:v copy`) e confirme AAC 5.1; o DSP de áudio permanece CPU.

Se NVENC não for utilizável, o seletor retorna `libx264`. Investigue runtime/dispositivo/build do FFmpeg sem remover o fallback CPU. Para retirar o host GPU, encerre o worker normalmente, respeitando o lease/heartbeat; a fila permanece acessível ao `cpu-video`. Nenhuma ação deste runbook autoriza alterações de contas, cobrança ou infraestrutura externa automática.

## Prontidão de modelos: somente `model-lab`

Esta seção trata da preparação integral de modelos no startup, exclusiva de
`model-lab`; não dispensa os requisitos das proteções avançadas de vídeo abaixo.

A classe `model-lab` é separada de `gpu-video` e atende os módulos legados que
exigem modelos. Para ela, configure cache persistente e manifesto de modelos
verificados (`ADVERSARIAL_VIDEO_MODEL_DIR`, `MODEL_MANIFEST_PATH`,
`MODEL_OFFLINE_REQUIRED=1`) antes de iniciar com `--worker-class model-lab` e ID
próprio. O runner prepara e verifica os modelos antes de reivindicar jobs.
Uma falha de prontidão impede claims de `model-lab`.

## Proteções avançadas de vídeo: gate por executor

Os caminhos-base `cpu-video`/`gpu-video` não exigem essa preparação integral de
`model-lab`. Já as proteções OCR/face/ensemble escolhidas no HV2/HV7 exigem sua
própria release e conjunto completo de capacidades verificados. No executor
serverless, essas opções permanecem fail-closed até uma release licenciada e
verificada ser publicada e sua prontidão confirmada ali. Presença de arquivos,
catálogo ou inventário de outro host não satisfazem essa exigência. Aplique
Alembic `0012` no control plane antes de atualizar os runners persistentes;
reinicie-os com a mesma revisão da aplicação.
