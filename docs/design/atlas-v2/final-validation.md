# Systems Atlas Visual Language V2 — iteração visual rejeitada

**Status atualizado:** o usuário rejeitou o acabamento dos assets por considerá-los piores que os atuais. Este documento conserva os resultados técnicos desta iteração; não é uma entrega aceita. Os assets estão em revisão.

A composição da fatia 1 foi aprovada pelo usuário com “aprovado” em 12/09/2026. A continuação implementa acabamento, seleção regional acessível e resiliência na mesma worktree `.worktrees/atlas-v2`, branch `feat/atlas-v2-blockout`, sobre `773022dee346f9e614b4b227aaf1b38fa721ec1c`. A execução permanece local; PR, merge, push e deploy não estão autorizados.

[Revisão visual final](final-review.html) · [Blockout aprovado](review.html) · [Capturas finais](final/captures.json) · [Comparação de desempenho](final-comparison.md)

## Comportamento entregue

O terreno contínuo, a composição triangular no desktop e vertical no mobile, a origem decorativa `00` e os anchors aprovados permanecem. CnesData ganhou bordas e encaixes nas camadas/gateway; LimnoPulse, painéis na estação e dois traços estáticos na água; Infrastructure, bevels e poucos painéis nos três nós e na camada compartilhada. A decoração nova é agrupada por material dentro de cada região/grupo semântico. Não há animação, tráfego entre projetos, vegetação dominante nem detalhes novos nas páginas de sistema.

O harness recarrega os quatro GLBs publicados e usa a mesma fábrica de mundo, materiais, luz, câmera, terreno e contato estático do Atlas e da Home. A seleção é um contorno SVG em HTML que acompanha a projeção da região; o mesmo contorno funciona sobre o poster, sem JavaScript e no primeiro frame completo. Anchors e contornos locais recebem escala, rotação e translação completas antes da projeção.

O contorno sólido identifica a seleção persistente. O contorno tracejado e o realce leve identificam hover/foco sem alterar URL ou substituir a seleção. O teclado tem outline amarelo independente das cores regionais. Clique/toque no canvas ativa o link HTML correspondente: fragmento, histórico, scroll nativo e foco chegam ao mesmo resumo, inclusive ao selecionar novamente o mesmo projeto. Arrastar a câmera não seleciona. `Explore …` continua abrindo a página do projeto. As superfícies de hit test pertencem a cada região; água, origem e decoração não interceptam raycasts.

`View 2D` restaura os pontos e posições autorais e mantém a seleção. Reset mantém estado/histórico. A Home reutiliza os mesmos modelos/posters, preservando hero, caption, CTA e carregamento progressivo. O controller, conteúdo, rotas, evidências, status, currículo, domínio, CNAME e dependências foram preservados.

## Resiliência e verificação

O Atlas usa uma deadline única de 15 segundos com relógio monotônico antes da montagem e da aceitação do primeiro frame. Depois do primeiro frame completo, visibilidade e interseção suspendem os desenhos; o retorno mostra o estado atual. O primeiro frame pode completar fora da área visível porque o Atlas mantém carregamento automático, incluindo fragmentos iniciais. A Home conserva sua ativação progressiva existente.

Testes de regressão reproduziram a falta de foco pelo canvas, a aceitação de conclusões tardias e desenhos durante resize oculto na versão aprovada. O teste de foco também detectou uma regra CSS geral mais específica; a regra do Atlas foi corrigida. A revisão independente identificou a dependência nova de uma API opcional e um gesto que volta ao ponto inicial. Ambos foram corrigidos e passaram na revisão das correções: sem `IntersectionObserver`, bounds e eventos de scroll/resize mantêm ativação e suspensão; o gesto guarda seu deslocamento máximo e não ativa um projeto ao voltar ao ponto inicial. Listeners pertencem ao ciclo de vida do mount.

Os testes de enquadramento usam retângulos HTML reais em 320, 360, 390, 700, 701, 768, 779, 780, 1440 e 1920px, nos dois extremos de zoom e quatro extremos de orbit. Verificam nomes ≥14px, alvos ≥44×44px, contenção, ausência de colisões e regiões sem sobreposição. A comparação com fragmento inicial mede o poster, o primeiro frame completo e a restauração após View 2D em 1440×900 e 390×844. A tolerância é ≤2 CSS px; os atributos autorais restaurados devem coincidir exatamente. Igualdade exata de floats de tela após scroll não é exigida.

Foram registrados [110 enquadramentos](final/atlas-label-framing.json). O [resumo](final/framing-summary.json) mostra mínimo de 14px para nomes e 44px de altura para os alvos, com diferença inicial medida de 0 CSS px nos anchors dos dez tamanhos. Os [contornos com fragmento inicial](final/first-frame-parity.json) também tiveram diferença poster/3D de 0 CSS px; ao restaurar o poster, a diferença máxima observada foi 0,000031px. Capturas: [poster desktop](final/fragment-poster-1440.png), [primeiro 3D desktop](final/fragment-first-3d-1440.png), [poster mobile](final/fragment-poster-390.png) e [primeiro 3D mobile](final/fragment-first-3d-390.png).

A inspeção no Chrome também confirmou o 3D ativo, a navegação até o resumo focado e os controles no viewport mobile. O nome usa `rgb(244,248,252)` sobre `rgba(10,25,39,0.96)`: contraste mínimo calculado de 15,11:1 mesmo admitindo branco sob o fundo translúcido; no fundo de seleção, 12,54:1. Ambos superam 4,5:1. Cores regionais permanecem nos índices e contornos; não codificam saúde operacional.

As [capturas finais](final/captures.json) registram 12 casos e 48 imagens: Atlas inicial 2D/3D, CnesData selecionado em 3D e após View 2D, Home 3D e Home sem JavaScript, em 1440×900 e 390×844. Cada caso tem viewport, página completa, painel e viewport centralizado no painel. Quatro imagens adicionais registram o fragmento inicial antes/depois do primeiro frame. O [manifesto](final/capture-manifest.json) fixa seus hashes. A inspeção visual confirmou continuidade do terreno, três silhuetas distintas, origem secundária, nomes mais legíveis que os adornos e a mesma composição no poster e runtime. Os posters são um pouco mais suaves pela compressão WebP.

Os [comandos finais](final/checks.json) passaram no mesmo código, com logs preservados:

| Comando | Resultado |
| --- | --- |
| `rtk npm test` | Typechecks e 46 testes aprovados; um teste exclusivo de build intencionalmente ignorado |
| `rtk npm run build` | 13 páginas; permanece o aviso existente de chunk minificado acima de 500 kB |
| `rtk npm run smoke` | Contratos estáticos e 16 testes de assets aprovados, incluindo o teste exclusivo de build |
| `rtk proxy env EXPLORER_BASE_URL=http://127.0.0.1:4324 npm run test:explorer -- --workers=1 --retries=0` | 97 testes aprovados, sem retries |
| `rtk npm run gallery:verify` | Galeria desktop/mobile sem JavaScript, fallback sem WebGL e viewer GLB aprovados |

A suíte inclui teclado, fragmentos e Back/Forward, movimento reduzido, no-JS, Save-Data, WebGL indisponível, falhas de import/modelo, deadline única e resultados tardios, contexto perdido, cancelamento, bfcache, repouso e suspensão fora da tela. Um rerun apenas dos três testes de enquadramento/paridade salvou os anexos JSON que o reporter padrão não grava em arquivos; a suíte completa não foi repetida.

## Geração e orçamento

A [geração em checkout descartável](final/generation.json) passou: a execução completa reproduziu os 22 assets e todos os metadados byte a byte. Os oito arquivos de detalhe e suas três entradas de metadados continuaram iguais à base. Em seguida, a geração parcial de `hub` preservou todas as entradas não solicitadas e removeu os IDs obsoletos inseridos no teste. Os inventários confirmam exatamente os modelos, posters e três destinos permitidos pela SA-07. Nenhum resultado descartável foi copiado de volta à implementação.

| Recurso | Bytes brutos finais | Limite |
| --- | ---: | ---: |
| CnesData GLB | 84.412 | — |
| LimnoPulse GLB | 139.400 | — |
| Infrastructure GLB | 46.476 | — |
| Origem `hub` GLB | 7.000 | — |
| Total de modelos; nenhuma textura externa | 277.288 | 700.000 |
| Poster overview desktop | 59.802 | 220.000 |
| Poster overview mobile | 47.688 | 150.000 |

## Preservação e limites

[Preservação final](final/preservation.json) verifica os 25 arquivos protegidos que continuam intactos e as três entradas de metadados de detalhe. A mudança planejada no launcher do Atlas é registrada separadamente. Os seis helpers/factories de detalhe também foram comparados com a fonte da base.

Os testes de recursos verificam a liberação única das geometrias dos dois ambientes responsivos e de geometrias/materiais de parsing tardio. A revisão confere que proxies de hit test e materiais novos pertencem ao mundo descartado. Isso não é uma instrumentação exaustiva de cada recurso de GPU em todos os cenários de falha.

As medições de laboratório usam Chromium com ANGLE/SwiftShader, rede e CPU controladas, três visitas por condição e diagnósticos de renderer separados. Não representam uma GPU móvel física nem uma promessa de produção. Antialiasing e compressão WebP impedem exigir pixels idênticos entre poster e canvas. A documentação Context7 foi solicitada novamente, mas a cota mensal permaneceu esgotada; a implementação e a revisão consultaram as fontes instaladas de Three.js/Fiber.
