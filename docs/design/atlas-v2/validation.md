# Systems Atlas V2 — blockout para avaliação

A fatia 1 está implementada na worktree `.worktrees/atlas-v2`, branch `feat/atlas-v2-blockout`, sobre `773022dee346f9e614b4b227aaf1b38fa721ec1c`. O checkout original e suas alterações de documentação foram preservados. A execução para no checkpoint visual solicitado pelo plano; as fatias 2–4 dependem dessa avaliação. Não houve commit, PR, merge ou deploy.

[Revisão visual interativa](review.html) · [Capturas do candidato](candidate/captures.json) · [Baseline](baseline/README.md) · [Inventário do candidato](candidate/inventory.json)

## Implementação

- Terreno baixo contínuo, contornos determinísticos e origem `00` discreta, sem grid dominante ou conexões radiais.
- CnesData em três camadas com gateway; LimnoPulse em bacia irregular com estação e três instrumentos estáticos; Infrastructure com três nós e uma camada compartilhada baixa. São volumes de blockout, ainda sem microdetalhes ou vegetação.
- Fonte visual editável `src/content/scenes/atlas-authoring.json`. A fábrica `atlas-world.mjs` recebe modelos já carregados e parâmetros de apresentação, sem controller, conteúdo de projetos ou metadados gerados.
- Harness, Atlas e Home compartilham mundo, câmera, luz e política de material/contato estático. Overview sem VSM, pós-processamento ou animação contínua. Detalhes mantêm suas fontes e renderização.
- Quatro GLBs exportados pelo pipeline e recarregados dos arquivos publicados para gerar os posters. Layouts e anchors provêm dessa mesma montagem.
- Labels HTML com nome de pelo menos 14 CSS px e alvo de pelo menos 44 × 44. Posição local transformada pela matriz completa do distrito; markup inicial usa os anchors de mundo gerados. Foco claro independente da cor regional.
- Enquadramento desktop triangular e mobile vertical. Limites autorais de câmera: desktop ±10° horizontal, ±3° vertical, zoom 0,9–1,1; mobile ±5°, ±2,5°, zoom 0,9–1,05. Reset, scroll vertical nativo e seleção ao retornar a 2D foram preservados.
- A Home usa os mesmos modelos/posters, mantendo seu hero, caption, CTA e ativação progressiva.

## Verificação executada

| Comando / verificação | Resultado |
| --- | --- |
| `rtk npm test` | Typechecks e 46 testes aprovados; 1 teste de build intencionalmente omitido e coberto pelo smoke |
| `rtk npm run build` | 13 páginas; aprovado. Aviso já existente de chunk minificado acima de 500 kB |
| `rtk npm run smoke` | Contratos estáticos, rotas, conteúdo e 16 verificações de assets aprovados |
| `EXPLORER_BASE_URL=http://127.0.0.1:4324 npm run test:explorer` via `rtk proxy env` | 89 testes aprovados; 1 worker, zero retries |
| `rtk npm run gallery:verify` | Desktop/mobile sem JS, fallback sem WebGL e viewer de GLB aprovados |
| Geração completa em checkout descartável + atualização parcial final | Todos os 22 assets e metadados reproduzidos exatamente; [relatório](generation.md) |
| Geração parcial `hub` com metadados aposentados injetados | Mantém todos os campos dos sete itens não solicitados e remove as entradas obsoletas |
| Paridade de anchors e retângulos reais dos labels | Diferença inicial ≤2 CSS px; sem corte ou colisão nos extremos testados |
| Preservação | [Hashes e fontes](preservation.json) confirmam detalhes, conteúdo, controllers/launchers, dependências, CNAME, currículo e Home |
| Revisão independente | Nenhum bloqueador da fatia 1; carregamento por identidade substitui dependência da ordem dos modelos |
| Página de revisão | Oito combinações base/candidato × estado; todas as capturas decodificam |

Logs: [navegador](candidate/browser-tests.log), [unitários](candidate/unit-tests.log), [smoke](candidate/smoke.log).

O teste de enquadramento mede os três retângulos em 320, 360, 390, 700, 701, 768, 779, 780, 1440 e 1920px: poster, primeiro 3D, dois extremos de zoom × quatro extremos de orbit e Reset. Verifica fonte/alvo, contenção, ausência de sobreposição e paridade inicial. Antes da correção ele reproduziu o corte de Infrastructure em 320px (−2,77px à esquerda) e a colisão CnesData/LimnoPulse. Depois passou em todos os tamanhos. Fixtures de clique passaram a usar projeção da maquete em vez do antigo deslocamento em relação ao label.

A suíte existente cobre teclado, histórico, seleção, touch/`pan-y`, movimento reduzido, no-JS, Save-Data, WebGL indisponível, falhas de import/inicialização/modelo, deadline única de 15 segundos, cancelamento, resultados tardios, contexto perdido, bfcache e repouso. Os testes da Home também cobrem suspensão offscreen/hidden e retomada. O descarte das geometrias de ambos os ambientes responsivos é verificado sem duplicação.

## Capturas

Capturas reais de visitas em 1440 × 900 e 390 × 844, incluindo viewport original, painel completo e página completa. O mapa mobile permanece no fluxo normal do documento; cabe dentro do seu painel 4:5 e não exige scroll interno. A captura com o painel à vista usa scroll da página.

| Estado | Desktop | Mobile |
| --- | --- | --- |
| Atlas 3D | [captura](candidate/atlas-3d-panel-viewport-1440x900.png) | [captura](candidate/atlas-3d-panel-viewport-390x844.png) |
| Atlas 2D sem JS | [captura](candidate/atlas-2d-panel-viewport-1440x900.png) | [captura](candidate/atlas-2d-panel-viewport-390x844.png) |
| CnesData selecionado em 3D | [captura](candidate/atlas-3d-selected-cnesdata-panel-1440x900.png) | [captura](candidate/atlas-3d-selected-cnesdata-panel-390x844.png) |
| Seleção preservada após View 2D | [captura](candidate/atlas-2d-selected-cnesdata-panel-1440x900.png) | [captura](candidate/atlas-2d-selected-cnesdata-panel-390x844.png) |
| Home 3D | [hero](candidate/home-3d-viewport-1440x900.png) | [hero](candidate/home-3d-viewport-390x844.png) |
| Home sem JS | [hero](candidate/home-poster-viewport-1440x900.png) | [hero](candidate/home-poster-viewport-390x844.png) |

## Medição comparável

[Baseline bruta](baseline/metrics.json) · [Candidato bruto](candidate/metrics.json) · [Comparação](comparison.md).

Doze visitas frias por versão (três por rota/viewport), executadas sequencialmente na mesma máquina, Chromium 153.0.8010.12, rede 10/1 Mbps decimais, latência 40ms, CPU ×4 e DPR 1. DCL/FCP são proxies de exibição de HTML, acompanhados por observação dos bounds/visibilidade do heading e CTA; a observação inicial de layout pode preceder pintura. No mobile o painel é rolado à vista após DCL para acionar a Home progressiva. Os recursos são medidos sem interceptação das respostas.

`renderer.info.render` é registrado após cada render em visitas diagnósticas separadas, com `info.autoReset=true`. Tempos/transferências dessas visitas não entram nas medianas porque a instrumentação das respostas altera sua entrega. Chamadas GL acumuladas em dois segundos ociosos são contabilizadas separadamente.

| Rota / viewport | Cena completa: base → candidato | Total de long tasks: base → candidato |
| --- | ---: | ---: |
| Atlas 1440 × 900 | 1.515,7 → 1.221,2 ms | 1.145 → 755 ms |
| Atlas 390 × 844 | 1.441,2 → 1.108,9 ms | 842 → 552 ms |
| Home 1440 × 900 | 1.315,5 → 1.089,8 ms | 1.002 → 538 ms |
| Home 390 × 844 | 1.396,3 → 1.033,4 ms | 905 → 519 ms |

A mediana até a cena completa caiu 17,2–26,0%, e o total de long tasks caiu 34,1–46,3%. Nenhuma das doze visitas do candidato excedeu em 20% a mediana da base na mesma condição para essas métricas, portanto não houve regressão que acionasse a revisão definida na seção de desempenho da Tech Spec.

| Orçamento | Resultado do candidato | Meta / gate |
| --- | ---: | ---: |
| Chamadas por render | 59 (base: 727) | ≤150 |
| Triângulos por render | 3.588 (base: 23.582) | ≤100.000 |
| Quatro modelos, bytes brutos; sem texturas externas | 179.396 | ≤700.000 |
| Poster desktop, bytes de corpo | 55.612 | ≤220.000 |
| Poster mobile, bytes de corpo | 44.236 | ≤150.000 |
| Desenhos em dois segundos ociosos | Zero em todas as visitas | Zero |
| Requests de assets de detalhe/falha ou entradas de detalhe/simulação | Zero nas rotas medidas | Zero |

O custo de transferência de JavaScript aumentou 4,8% no Atlas e 5,7% na Home; o de modelos caiu 6,8%. Os posters aumentaram 59,9% no desktop e 50,5% no mobile. Esse aumento foi revisado: corresponde a 20.956 e 14.938 bytes de corpo adicionais, fica abaixo de um terço de cada orçamento e, nas visitas medidas, o evento de carregamento dos posters ocorreu mais cedo. É um custo explícito da nova composição a acompanhar no acabamento, não uma melhoria de tamanho.

O script, browser, perfil, dependências e configuração de build foram comparados. Os 135 hashes de fontes e 72 do build permaneceram iguais ao inventário do candidato após a medição; os corpos de 17 respostas das rotas/recursos medidos coincidem com os artefatos do build. A verificação de isolamento usa caminhos observados e entrypoints conhecidos, sem inferir ausência de todo símbolo de detalhe nos chunks compartilhados.

## Limites e continuação

Este é um blockout para aprovar composição, silhueta e leitura. Permanecem para depois da aprovação: acabamento dos landmarks, decoração agrupada, contornos regionais de seleção, hover/foco transitório, unificação da ativação canvas/HTML e a revisão final de resiliência/evidências. O canvas ainda preserva o comportamento anterior de seleção sem scroll/foco no resumo; os asserts antigos desse comportamento só serão alterados junto com a fatia 3. A comparação dedicada do primeiro frame com fragmento inicial selecionado também pertence à próxima fatia.

As medições locais usam ANGLE/SwiftShader, não uma GPU móvel física. O campo `browser.executablePath` dos JSONs é o caminho padrão retornado pelo Playwright; o headless launcher deste ambiente usa `chromium_headless_shell-1243`. A versão vem do browser em execução. Os três runs caracterizam este build/perfil, sem constituir promessa de desempenho em produção. A meta visual é avaliada nas capturas; igualdade byte a byte dos posters só foi demonstrada no ambiente de geração registrado.

A documentação Context7 foi solicitada, mas o MCP respondeu que a cota mensal estava esgotada. A API de transformação foi conferida na documentação oficial de Three.js e na versão instalada 0.183.2. A spec e o guia fornecidos foram preservados neste diretório como contexto; a prancha original e suas anotações continuam no checkout original e não foram publicadas como assets do site.
