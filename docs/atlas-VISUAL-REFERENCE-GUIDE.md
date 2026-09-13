# Guia das referências visuais
## Systems Atlas · Visual Language V2

**Status:** referência proposta, não screenshot do site implementado.  
**Fonte:** imagem gerada na conversa de 12/09/2026, preservada sem re-encode em `references/concept-board.png`.  
**Regra:** a Tech Spec prevalece sobre detalhes incidentais da imagem.

## Como ler este pacote

Começar pela prancha para entender a atmosfera. Em seguida, abrir as versões anotadas para identificar as correções. Usar o JSON para regras e zonas de composição; confirmar posições finais no renderer real.

As anotações SVG são editáveis e portáteis, com o raster incorporado. A geometria do cenário permanece raster: não são plantas CAD, curvas vetorizadas nem GLBs. Os recortes não acrescentam detalhe que não exista no original.

## R00 — prancha conceitual

**Arquivo:** `references/concept-board.png`.

Adotar o fundo navy, a cartografia fina, a assimetria, a coerência entre desktop/mobile e as três famílias de formas. A cena precisa parecer uma composição autoral, não uma tela genérica de dashboard.

Não reproduzir o brilho, a floresta e o realismo integralmente. A prancha é mais densa do que a direção implementável: a versão final deve deixar os sistemas e seus nomes dominarem. O nível de detalhe pode ser menor sem reduzir a ambição visual.

A ordem pública é a já existente: `01 CnesData`, `02 LimnoPulse`, `03 Infrastructure`. O `00` é um elemento cartográfico secundário.

## R01 — overview desktop

**Recorte:** `references/crops/01-desktop-concept.png`.  
**Revisão anotada:** `references/annotated/01-desktop-review.svg` e sua prévia PNG.

**Preservar:** CnesData superior/esquerda, LimnoPulse direita, Infrastructure inferior/esquerda; um território comum que conduz o olhar; bastante espaço escuro entre labels e objetos.

**Corrigir:**

| Marca | Decisão para implementação |
|---|---|
| 1 · continuidade | Usar conexões amplas de terreno baixo. Não trocar três bases quadradas por três ilhas igualmente isoladas. A continuidade não precisa de malha única. |
| 2 · densidade | Reduzir vegetação e marcas secundárias. Não colocar objetos decorativos em toda área livre. |
| 3 · CnesData | Tornar as camadas e o gateway mais claros; reduzir a leitura de campus corporativo. |
| 4 · origem | Remover protagonismo do centro. Nenhum cabo ou seta pode indicar integração entre projetos. |
| 5 · labels | Recriar nomes em HTML com contraste e tamanho final de interface; os textos da imagem não são assets. |
| 6 · Infrastructure | Preservar três nós e camada compartilhada. Tratar como identidade ilustrativa, não inventário real. |

A cartografia não deve competir com o contorno dos landmarks. O mapa precisa continuar legível em escala reduzida no hero da Home.

## R02 — overview mobile

**Recorte:** `references/crops/02-mobile-concept.png`.  
**Revisão anotada:** `references/annotated/02-mobile-review.svg` e PNG.

A referência mostra uma composição vertical, não um crop central do desktop. Preservar essa intenção: CnesData acima, LimnoPulse no meio/direita, Infrastructure abaixo/esquerda.

A proporção estreita da prancha não substitui automaticamente o container `4:5` atual. Adaptar os objetos ao espaço disponível e testar 390px e 360px. Não produzir um cenário tão alto que esconda o último projeto por exigir scroll dentro do mapa.

Os labels finais devem ser maiores que os da prancha, com nome de pelo menos 14 CSS px e alvo de 44 × 44 CSS px. Não usar alinhamento de texto em um ponto isolado sem verificar o retângulo inteiro. O fundo pode perder pequenos contornos no mobile; o nome do projeto não pode desaparecer.

Manter scroll vertical nativo. Não exigir orbit/zoom para encontrar um projeto. A ordem semântica de teclado permanece estável mesmo quando a geometria muda de posição.

## R03 — estudos dos landmarks

**Recortes:**

- `references/crops/03-cnesdata-study.png`
- `references/crops/04-limnopulse-study.png`
- `references/crops/05-infrastructure-study.png`

Esses três recortes são material para modelagem. A linha de cards da prancha não é uma nova seção a adicionar ao Atlas ou à Home.

| Projeto | Reconhecimento desejado | O que simplificar | O que não inferir |
|---|---|---|---|
| CnesData | Camadas horizontais, modularidade, passagem/gateway | Fachadas, vegetação, pavimentos | Que todos os módulos são etapas implantadas ou serviços reais |
| LimnoPulse | Água irregular, margem, instrumentos e estação | Árvores, contagem de boias, reflexos | Frota de sensores, localização ou telemetria ao vivo |
| Infrastructure | Três nós separados, camada compartilhada mais baixa | LEDs e grades repetitivos, paisagismo | Topologia municipal real, HA demonstrada ou recuperação medida |

Não transformar a metáfora arquitetônica em fonte de dados. Somente páginas de projeto verificadas podem atribuir identidade técnica a componentes ou descrever um fluxo. Overview não recebe labels de microserviços.

## R04 — aplicação na Home

**Recorte:** `references/crops/06-home-concept.png`.  
**Revisão anotada:** `references/annotated/03-home-review.svg` e PNG.

Adotar a relação entre texto à esquerda e Atlas à direita, junto à sensação de continuidade da linguagem visual. Preservar o texto e os links existentes do site: a copy produzida na imagem não foi validada como conteúdo.

Não copiar `Home / Atlas / About` da imagem para o menu. O modelo canônico mantém `Work → /explore/`. Também não inserir seletores por distrito dentro da Home: a figura apresenta, e `Explore my work` conduz ao Atlas.

O hero deve continuar funcionando enquanto os modelos não carregam. A mesma maquete pode ter um enquadramento adaptado, mas não um segundo estilo de terreno, luz ou materiais.

## Estados visuais que a prancha não especifica

A ausência de um estado na imagem não autoriza improvisar comportamento.

| Estado | Regra de arte | Regra funcional |
|---|---|---|
| Inicial | Três regiões equilibradas | HTML e poster imediatos |
| Hover | Realce fino e local | Não navega nem altera fragmento |
| Foco | Outline claro e independente da cor de região | Navegação de teclado preservada |
| Selecionado | Contorno regional e label marcado | Mesmo controller e fragmento existentes |
| 2D | Mesma identidade e posição inicial | Mantém todos os destinos |
| Movimento reduzido | Transição instantânea | Mesmo conteúdo e resultado |

Não desenhar uma região “offline” ou “com erro” para demonstrar seleção. O Atlas não apresenta estado operacional.

## Hierarquia visual de aprovação

1. **Reconhecimento:** são três sistemas diferentes mesmo sem ler o nome?
2. **Coesão:** pertencem à mesma cartografia ou ainda parecem tiles independentes?
3. **Leitura:** os nomes são mais visíveis que a floresta, as linhas e o marcador central?
4. **Honestidade:** um visitante poderia interpretar a arte como uma integração ou implantação real não demonstrada?
5. **Paridade:** o primeiro frame WebGL preserva o que o poster prometeu?

O blockout precisa passar pelas primeiras três perguntas antes dos microdetalhes. Honestidade e paridade são condições da entrega final, não refinamentos opcionais.

## Arquivos de contrato

`design/visual-contract.json` descreve tokens, identidades, intenção de layout, restrições de interação e orçamento proposto. Coordenadas normalizadas descrevem o frame de composição, não o mundo 3D. A câmera deve ser calibrada no repositório.

`design/reference-manifest.json` registra hash do original, recortes em pixels, outputs e proveniência. Os recortes são reproduzíveis a partir do PNG; a imagem generativa original não é reproduzível por essas coordenadas nem por um prompt.

`index.html` é uma galeria offline do pacote, não uma página a publicar em `public/`.
