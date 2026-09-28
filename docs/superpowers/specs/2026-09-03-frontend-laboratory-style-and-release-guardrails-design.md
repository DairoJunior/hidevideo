# Frontend Laboratory Style and Release Guardrails — Design

## Objetivo

Aplicar ao frontend estático existente uma linguagem visual clara de laboratório editorial, inspirada nas referências aprovadas, sem mudar a ordem, a disposição semântica, os textos, os campos ou o comportamento dos módulos. Ao mesmo tempo, impedir que alterações futuras quebrem silenciosamente o catálogo, os payloads ou o botão de processamento.

## Limites da mudança visual

- O documento HTML mantém a mesma hierarquia operacional: cabeçalho, trilho de etapas, upload, seleção de modo, configurações, processamento, resultado e guia.
- Nenhum texto funcional, opção, módulo, identificador DOM ou handler é renomeado ou removido.
- O trabalho visual fica concentrado em CSS. Mudanças no HTML são permitidas apenas para atualizar versões de assets e atributos não textuais necessários à acessibilidade.
- A interface continua responsiva, utilizável por teclado e compatível com preferência de movimento reduzido.

## Direção visual

- Fundo `papel técnico` claro com uma grade azul de baixa opacidade.
- Tipografia principal em azul-marinho, com títulos de aparência condensada usando fontes locais do sistema.
- Azul elétrico para ações, seleção e foco; ciano e magenta somente como acentos funcionais.
- Cards brancos translúcidos, cantos discretos, bordas técnicas e sombras rasas.
- Cabeçalho e barra de resultado/processamento usam contraste forte em azul-marinho.
- Estados ativos recebem borda lateral/superior e não dependem somente de cor.
- Animações são curtas e funcionais, sem alterar a geometria dos blocos.

## Guardrails de confiabilidade

1. O CI executa tanto pytest quanto todos os testes JavaScript do frontend.
2. Cada família de módulo constrói seu próprio payload sem contaminar o estado de outra família.
3. Uma matriz executável gera payloads reais de HV1–HV7, Hide Image 1–2 e Metadados + Ruído; o backend valida todos com `ProcessRequest`.
4. Um verificador de wiring confirma que cada modo visível possui configuração e caminho de processamento correspondente.
5. Um verificador de assets confirma que os hashes declarados no HTML correspondem aos arquivos entregues e que o service worker mantém a mesma versão.
6. O fluxo de erro sempre revela a seção de processamento e uma mensagem legível.

## Estratégia de testes

- Escrever cada teste de regressão antes da implementação e confirmar a falha esperada.
- Usar o Node test runner sem introduzir uma cadeia npm desnecessária.
- Executar a matriz JavaScript como processo real a partir do pytest e validar os valores com o modelo Pydantic real.
- Validar comportamento e contratos; não depender de buscas frágeis por uma linha de implementação.
- Fazer smoke test visual e de interação no frontend local servido pelo FastAPI, em desktop e viewport estreito.

## Critérios de aceite

- Todo módulo atualmente visível continua visível e selecionável.
- Upload, seleção, configuração, estimativa, processamento, erro e resultado continuam conectados.
- Todos os textos visíveis permanecem idênticos.
- A ordem dos elementos e dos módulos permanece idêntica.
- O novo tema corresponde à referência: claro, quadriculado, editorial, técnico, azul-marinho e azul elétrico.
- Testes JavaScript e Python passam localmente e estão cobertos pelo CI.
- Nenhum cache aponta para conteúdo antigo.
- Não há commit nem push nesta entrega sem nova autorização explícita.
