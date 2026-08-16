# Relatório de processamento web — HV2

Data do teste: 16 de agosto de 2026

Ambiente: produção (`https://hidevideo.pro`)

Job: `77240522-7943-4333-8ac1-5385cc1b4be4`

Worker: `gpu-a6000-01` — NVIDIA RTX A6000 48 GB

## Resultado

O upload multipart, a persistência no PostgreSQL/Supabase, a fila distribuída,
o processamento HV2 e a gravação do resultado no Cloudflare R2 foram validados.
O job terminou como `completed` e o artefato final respondeu `HTTP 200` no R2.

| Item | Valor |
|---|---:|
| Módulo | Hide Video 2 |
| Entrada | `Criativo - Viral objetos animados-1.mp4` |
| Tamanho de entrada | 78.396.206 bytes (74,76 MiB) |
| Tamanho de saída | 57.959.722 bytes (55,27 MiB) |
| Redução de tamanho | 26,07% |
| Início do job | 07:22:19 UTC |
| Conclusão | 07:30:43 UTC |
| Tempo total, incluindo diagnóstico/recuperação | 8 min 24 s |
| Segunda tentativa efetiva | aproximadamente 3 min 06 s |
| Tentativas adicionais | 1 |
| Integridade da saída | SHA-256 registrado e objeto confirmado no R2 |

## Recursos observados

| Recurso | Observação |
|---|---|
| RAM do worker | pico aproximado de 25,09 GiB; retorno para 1,71 GiB após concluir |
| Limite do container | 48 GiB |
| VRAM | aproximadamente 804 MiB após carga dos modelos |
| GPU | amostras de 10 s registraram 0% de utilização; eventuais picos curtos podem não ter sido capturados |
| CPU | predominantemente 100% de um núcleo; pico amostrado de 234,51% |
| Temperatura da GPU | 31–34 °C |
| Reinícios | zero nos serviços worker, web e tunnel |
| Fila final | zero jobs pendentes |

O perfil observado mostra que este fluxo HV2 foi limitado principalmente por
decodificação/preparação em CPU e manutenção dos frames em RAM, não por VRAM.

## Incidente detectado e corrigido

Na primeira tentativa, o peso `yolov8n.pt` ainda não existia no cache persistente.
A biblioteca tentou gravá-lo no diretório raiz somente leitura do container e o
pipeline falhou antes de usar a GPU. O upload permaneceu intacto no R2.

Correções aplicadas durante o teste:

1. o peso oficial foi baixado para o volume persistente;
2. o SHA-256 foi validado antes da instalação;
3. a resolução de pesos ausentes passou a apontar sempre para o cache gravável;
4. o container foi reconstruído e somente o worker foi reiniciado;
5. o lease expirado foi reencaminhado de forma transacional;
6. o mesmo upload foi processado novamente e concluído com sucesso.

## Pontos de melhoria identificados

- A interface distribuída não persistiu os estágios intermediários: o banco ficou
  em 0% durante o processamento e saltou para 100% ao concluir. O processamento
  ocorreu normalmente, mas a experiência visual precisa de heartbeat/progresso
  persistido pelo worker.
- O pico de 25 GiB confirma que o pipeline ainda mantém muitos frames decodificados
  simultaneamente. Recomenda-se processamento em janelas/streaming para reduzir
  RAM e permitir maior concorrência segura.
- Falhas de execução aguardam o vencimento do lease para nova tentativa. Uma
  liberação imediata e atômica do lease reduziria o tempo de recuperação.
- O cache inicial de modelos deve ser pré-aquecido no provisionamento de cada nova
  GPU para que o primeiro usuário não pague esse custo.

## Estado final

- Aplicação web: ativa
- Cloudflare Tunnel: ativo
- Worker GPU: ativo
- PostgreSQL/Supabase: pronto, revisão `0007`
- Cloudflare R2: leitura do resultado confirmada
- Resultado disponível para download pela aplicação web
