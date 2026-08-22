# HV5 — Pipeline defensivo composto

## Objetivo

Adicionar um quinto módulo de processamento que componha recursos já existentes no projeto em um fluxo único, configurável e testável. O HV5 deve preservar a experiência visual e o áudio, operar com uso previsível de memória e permanecer isolado dos fluxos HV1–HV4.

O componente de conteúdo adulto será exclusivamente defensivo: detectar, avisar e bloquear. O HV5 não tentará ocultar conteúdo adulto nem reduzir a capacidade de sistemas de moderação detectá-lo.

## Escopo funcional

O HV5 executará, nesta ordem:

1. Validação do arquivo, duração, formato e limites de recursos.
2. Detecção defensiva de conteúdo adulto. Uma detecção acima do limiar encerra o job com estado bloqueado, mensagem segura ao usuário e diagnóstico técnico disponível apenas ao administrador.
3. Perturbação otimizada pelos componentes de ensemble, diversidade de embeddings e robustez à recompressão.
4. Aplicação da transformação LSB sobre os quadros resultantes.
5. Remux de áudio sem modificação desnecessária e validação do arquivo final.

## Configuração pública

- `lsb_mode`: `cloak` ou `embed`.
- `lsb_intensity`: intervalo de 0 a 1.
- `lsb_affect_bits`: 1 a 3; padrão 1.
- `diversity_intensity`: intervalo de 0 a 1, mapeado internamente para um peso conservador.
- `compression_robust`: habilitado ou desabilitado.
- `compression_quality_min` e `compression_quality_max`: limites validados para a amostragem EOT.
- `ensemble_enabled`: habilitado ou desabilitado.
- `ensemble_profile`: perfil fechado e validado pelo backend; nomes internos dos modelos não são exibidos a usuários comuns.

O frontend não enviará pesos arbitrários de modelos, caminhos de arquivos nem nomes de classes Python.

## Reutilização e isolamento

O HV5 será uma nova composição/orquestração, não uma cópia dos algoritmos. Ele reutilizará:

- `backend/attacks/lsb_attack.py`
- `backend/attacks/embedding_diversity.py`
- `backend/attacks/compression_robust.py`
- `backend/attacks/ensemble_gradient.py`
- a infraestrutura de processamento em lote e persistência já usada pelos demais módulos

O detector de conteúdo adulto será invocado como guarda anterior ao ataque. O código existente de supressão NSFW não fará parte do HV5.

## Fluxo de dados e memória

- O arquivo de entrada permanece em armazenamento/arquivo temporário, nunca como um único buffer em memória.
- Quadros são processados em lotes limitados e liberados após a escrita.
- O áudio é copiado ou transcodificado por processo externo com caminhos de arquivo controlados.
- Saídas parciais são mantidas em diretório temporário por job e removidas no encerramento bem-sucedido ou em falha.
- O job só é marcado como concluído depois de validar contêiner, duração, vídeo, áudio e existência do objeto final.

## Estados e erros

Estados adicionais ou normalizados:

- `queued`
- `validating`
- `screening`
- `processing`
- `finalizing`
- `completed`
- `blocked`
- `failed`

Usuários comuns recebem mensagens genéricas em português. Administradores recebem a etapa técnica, o código de erro e métricas operacionais, sem segredos ou caminhos sensíveis.

## Interface e administração

- Adicionar cartão “Hide Video 5” na seleção de módulos.
- Exibir painel próprio com os controles de LSB, intensidade de diversidade, compressão robusta e ensemble.
- Adicionar HV5 à lista de módulos liberáveis no painel administrativo.
- Preservar a regra de que administradores veem todos os módulos.
- Descrever o recurso de conteúdo adulto como “Proteção de conteúdo sensível: detectar e bloquear”.

## Compatibilidade

- Requisições HV1–HV4 permanecem inalteradas.
- Configurações HV5 têm defaults conservadores e validação estrita no backend.
- Jobs antigos continuam legíveis.
- O módulo local pode executar sem R2; o módulo web utiliza a abstração de armazenamento configurada no ambiente.

## Segurança

- Rejeitar valores fora dos limites e campos desconhecidos na configuração HV5.
- Não aceitar seeds, caminhos ou comandos não confiáveis diretamente em subprocessos.
- Não expor nomes de modelos ou mensagens internas a usuários comuns.
- Não registrar tokens, URLs com credenciais ou conteúdo dos arquivos.
- Bloquear o processamento quando a triagem defensiva de conteúdo adulto ultrapassar o limiar configurado no servidor.
- Manter limites de concorrência, duração e tamanho existentes.

## Testes e critérios de aceite

1. Validação de contrato aceita `hv5` e rejeita configurações inválidas.
2. HV1–HV4 continuam passando nos testes existentes.
3. LSB `cloak` e `embed` são aplicados com intensidades e bits válidos.
4. O regulador de diversidade altera o peso interno dentro de faixa conservadora.
5. EOT/compressão e ensemble podem ser ativados e desativados independentemente.
6. Conteúdo adulto acima do limiar gera `blocked` antes da transformação.
7. Usuário comum nunca recebe nomes de modelos nem traceback; administrador recebe diagnóstico técnico sanitizado.
8. Um vídeo de teste real produz arquivo válido, com áudio e duração compatíveis.
9. O pico de memória permanece limitado pelo tamanho do lote, não pelo tamanho total do vídeo.
10. O painel administrativo permite liberar ou revogar HV5.

## Fora de escopo

- Ocultar conteúdo adulto de sistemas de moderação.
- Garantir evasão de classificadores ou plataformas externas.
- Treinar novos modelos.
- Alterar as políticas e configurações dos módulos HV1–HV4.
