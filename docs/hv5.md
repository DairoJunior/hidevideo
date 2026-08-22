# Hide Video 5

O Hide Video 5 é um pipeline experimental de processamento defensivo de vídeo. Ele combina ajustes estatísticos de pixels, diversidade leve, robustez a diferentes níveis de compressão e avaliação em conjunto, usando processamento quadro a quadro para limitar o consumo de memória.

## Controles

- **Proteção estatística:** `cloak` adapta pequenas alterações ao conteúdo; `embed` usa um padrão controlado.
- **Intensidade LSB:** regula a intensidade entre 0% e 100%.
- **Bits afetados:** limita as alterações aos 1–3 bits menos significativos.
- **Diversidade:** regula uma variação leve entre 0% e 60%.
- **Robustez à compressão:** considera uma faixa de qualidade definida pelo servidor.
- **Proteção em conjunto:** oferece os perfis `leve` e `equilibrado` sem expor detalhes internos ao usuário comum.

## Triagem defensiva

Antes de qualquer transformação, até 12 quadros espaçados são analisados em memória. Conteúdo que excede o limiar de segurança é bloqueado, e nenhum ataque é criado ou executado. Os quadros da triagem não são gravados. Se os pesos especializados e verificados da triagem não estiverem instalados, o sistema falha de forma segura em vez de usar uma classificação aleatória.

## Requisitos de execução

Para execução local, o aplicativo desktop deve informar pelo menos 16 GiB de memória, 8 GiB de espaço temporário, FFmpeg, acelerador CUDA ou MPS e todos os artefatos verificados exigidos. Em CUDA, são exigidos 8 GiB de VRAM. Quando o computador não atende ao perfil e a rota está em modo automático, o processamento é enviado para a fila de nuvem.

## Códigos operacionais

- `content_policy_blocked`: o conteúdo foi bloqueado pela triagem defensiva.
- `content_screening_unavailable`: os pesos especializados de triagem não estão disponíveis ou verificados.
- `output_validation_failed`: o arquivo final não passou pelas verificações de existência, decodificação ou duração.
- `insufficient_local_capability`: a máquina local não atende ao perfil mínimo.

Usuários comuns recebem mensagens genéricas em português. Detalhes técnicos são preservados apenas para administradores.

## Limitações

O HV5 não garante aprovação, evasão ou comportamento específico em plataformas externas. Resultados dependem do conteúdo, da codificação, do hardware e de mudanças nos sistemas de terceiros. A triagem por amostragem reduz custo, mas não equivale a uma revisão integral de cada quadro.

## Classificador defensivo

A triagem usa o Yahoo Open NSFW, fixado no commit
`a4e13931465f4380742545932657eeea0a10aa48` e distribuído sob BSD-2-Clause.
Os arquivos de definição e pesos estão no manifesto imutável, com SHA-256
verificado, e são sincronizados pelo R2 antes de o worker ficar pronto. O
runtime nunca baixa pesos por conta própria. Se qualquer artefato estiver
ausente, alterado ou incompatível, o HV5 falha fechado com
`content_screening_unavailable`.
