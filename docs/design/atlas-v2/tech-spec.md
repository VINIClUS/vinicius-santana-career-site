# Systems Atlas — Visual Language V2
## Tech Spec · cartografia, assets e apresentação progressiva

**Data:** 12 de setembro de 2026  
**Revisão:** 1.0 — proposta revisada, pronta para avaliação  
**Repositório:** `VINIClUS/vinicius-santana-career-site`  
**Base inspecionada:** `773022dee346f9e614b4b227aaf1b38fa721ec1c` — SA-07 / PR #44  
**Site consultado:** `https://dev.vinisantana.com`  
**Destino sugerido no repositório:** `docs/superpowers/specs/2026-09-12-systems-atlas-visual-language-v2.md`  
**Escopo:** `/explore/`, assets do overview e reaproveitamento visual na Home.  
**Estado da entrega:** documentação e referências de design; não é implementação, aprovação de release nem benchmark novo.

> Um território cartográfico contínuo, com três regiões técnicas reconhecíveis. O Atlas apresenta os projetos; as páginas de projeto explicam sua arquitetura e comportamento.

---

## 1. Decisão de produto e precedência

Evoluir o Atlas existente, sem refazer o site. A mudança central é substituir a composição de maquetes sobre bases quadradas, chão escuro e grid uniforme por uma **cartografia técnica abstrata**, na qual CnesData, LimnoPulse e Infrastructure compartilham o mesmo ambiente, mas possuem silhuetas próprias.

Esta proposta substitui somente decisões visuais conflitantes da especificação de navegação de 11/09: fundos, bases dos distritos, aparência do hub, conexões decorativas, labels e seleção. Mantém as responsabilidades e contratos daquela especificação [S2].

A precedência é:

1. Conteúdo verificado, evidências, acessibilidade, navegação e contratos dos controllers.
2. Requisitos normativos desta Tech Spec e os contratos preservados de [S2].
3. `design/visual-contract.json` e anotações técnicas deste pacote.
4. Guia de referências e composição da prancha conceitual.
5. Detalhes incidentais produzidos pela imagem generativa.

Uma imagem não pode autorizar uma funcionalidade, status de implementação, métrica, integração ou mudança de navegação. A prancha também não é um alvo de equivalência pixel a pixel para o renderer.

## 2. O que permanece intacto

Preservar `Home → Systems Atlas → Project → Evidence`, as três páginas canônicas e a navegação pública existente. `Work` continua apontando para `/explore/`; não adicionar um item concorrente `Atlas` ao header. A Home mantém uma única ação principal de descoberta: `Explore my work`.

Public Health permanece contexto de domínio; Observability, capacidade transversal. Nenhum dos dois volta a ser distrito. Não reintroduzir globo, catálogo Work, componentes aposentados ou posters removidos pela SA-07 [S1, S3].

Preservar conteúdo, links de evidência, qualificadores de status, currículo, CNAME, domínio, hosting, metadados canônicos e compatibilidade `/work/*`. Não atualizar dependências como parte desta entrega. Astro, Three.js, React Three Fiber e os launchers explícitos continuam válidos.

Não implementar novas simulações, failover encadeado, retorno de quorum, auto-start, scaling, pipeline de dados completo ou ciclo de alertas neste escopo. Essas evoluções pertencem aos System Views e aos respectivos contratos de projeto. A arte do Atlas pode preparar uma identidade reutilizável, mas não inventa comportamento.

## 3. Base auditada e problema a resolver

A inspeção inicial usou SA-06 (`c686a471…`). Durante a continuação, a `main` avançou para SA-07 (`773022de…`), removendo superfícies e assets aposentados sem uma reformulação visual do overview. Esta é a base desta proposta [S1, S3].

| Observação na base | Consequência para esta revisão |
|---|---|
| A composição em runtime inclui plano, `GridHelper`, hub e conectores radiais [S4]. | Trocar o ambiente, não apenas sua cor. |
| As maquetes são procedurais; bases e paisagismo são amplamente compartilhados [S5]. | Preservar a editabilidade, mas diferenciar silhuetas e implantação. |
| O harness de posters e a composição de runtime configuram parte do visual separadamente [S4, S6]. | Unificar o mundo visual, a iluminação e a câmera usados no overview. |
| O Atlas já possui seleção externa ao renderer e alternativa HTML [S7]. | Aprimorar a apresentação sem criar um segundo estado de produto. |
| A Home já reutiliza os modelos do overview [S3, S8]. | Fazer a melhoria chegar à Home sem torná-la outro seletor. |

Os registros SA-07 reportam, em medições locais, aproximadamente 157.563 bytes transferidos de JavaScript e 193.844 bytes de modelos para a Home aprimorada; o repouso observado não gerou novos desenhos. São resultados históricos daquele build e daquele ambiente, não medidas realizadas nesta entrega [S3]. O orçamento futuro considera custo de inicialização e quantidade de objetos, não apenas tamanho de GLB.

A consulta ao site verificou HTML público e destinos. Esta entrega não executou o build do repositório, a suíte do site ou uma nova auditoria visual do deployment.

## 4. Abordagem escolhida

| Alternativa | Avaliação |
|---|---|
| Mudar somente materiais, cores e detalhe dos objetos atuais | Menor esforço, mas preserva a sensação de três miniaturas independentes. Não resolve o problema principal. |
| **Território procedural compartilhado + landmarks distintos** | **Escolhida.** Muda a identidade visual, reutiliza stack e pipeline e mantém uma fonte editável para o Codex. |
| Cidade/mundo 3D completo, navegação livre e assets fotorrealistas | Amplia escopo, aumenta trabalho de arte e introduz problemas que a descoberta de três projetos não exige. Fora desta revisão. |

Usar **cartografia escura + miniaturas arquitetônicas estilizadas + linguagem editorial técnica**. O objetivo é riqueza de composição e legibilidade, não maximizar realismo ou quantidade de efeitos.

## 5. Composição do território

### 5.1 Camadas visuais

A cena contém, do fundo para a frente:

| Camada | Função e regra |
|---|---|
| Campo escuro | Integra o mapa à página. Sem textura de estrelas ou grade infinita dominante. |
| Superfície contínua | Terreno abstrato baixo, com variações locais de altura; não três bandejas isoladas. |
| Cartografia | Curvas e traços discretos que organizam o espaço sem imitar geolocalização real. |
| Regiões | Áreas reconhecíveis pela geometria, não apenas pela cor. |
| Landmarks | Objetos principais de cada projeto, com prioridade visual sobre o cenário. |
| Labels HTML | Nomes, índices e ações legíveis; nunca texto essencial embutido no GLB ou no poster. |

A continuidade é **visual**, não uma exigência de malha única. Segmentos de terreno podem ser objetos separados quando compartilham altura, material e transições. Usar corredores largos de relevo baixo, não pontes ou cabos que pareçam conectar aplicações.

Não adicionar edifícios de fundo, colônias de nós ou regiões vazias que pareçam projetos futuros. A cena sempre contém exatamente três destinos.

### 5.2 Topografia

Começar com uma superfície de poucas elevações, contornos determinísticos e base escura. O mapa não tem latitude, longitude, fronteiras políticas, escala em quilômetros ou nomes de localidades.

As curvas são linguagem cartográfica abstrata, não isolinhas de um modelo geográfico mensurado. Se o implementador escolher derivá-las de um campo de altura, o campo deve ter seed fixo e ser compartilhado entre geração e runtime. Não é obrigatório implementar um gerador topográfico genérico.

O grid atual deixa de ser o fundo principal. Marcas de registro e pequenos segmentos ortogonais podem existir localmente, desde que secundários. Não inserir `GridHelper` adicional somente no modo 3D.

A vegetação é pontuação, não tema. Usar poucos grupos junto a LimnoPulse e às bordas; CnesData e Infrastructure precisam parecer regiões técnicas. Não copiar a floresta densa da prancha. As áreas ao redor de labels permanecem calmas.

### 5.3 Origem cartográfica e conexões

Substituir o cubo central por um pequeno marcador de origem: anel baixo com cruz de registro, sem edifício, plataforma própria ou efeito de energia. A anotação `00` pode existir, mas é decorativa, não numerada como projeto, clicável ou incluída na ordem de tabulação.

O nome interno `hub` ou o caminho `hub.glb` podem ser preservados para reduzir migração. O significado visual muda; não é necessário renomear o subsistema inteiro.

Remover o padrão de três linhas saindo de um sistema central. Curvas de contorno podem atravessar áreas do mapa, mas **não terminar em portas de máquinas nem carregar setas, pacotes, pulsos ou animações entre projetos**. Nenhuma conexão entre CnesData, Infrastructure e LimnoPulse é afirmada.

Manter uma nota curta de contexto no Atlas: `Conceptual portfolio map — not a deployed network.` Ela complementa uma composição honesta; não deve corrigir uma falsa topologia visual.

## 6. Direção de arte dos assets

### 6.1 CnesData · 01 · região de dados

Silhueta: implantação escalonada, com camadas horizontais, um gateway reconhecível e poucos volumes verticais. Deve diferir de um condomínio de escritórios ou de outro datacenter.

A metáfora principal é organização, contrato e transformação de dados. Usar terraços, faixas de armazenamento e módulos de entrada. Não desenhar cada etapa como uma instalação em produção, não adicionar um logotipo de cloud e não criar um dashboard com números fictícios.

No overview, os módulos são abstratos e não recebem labels técnicos de componentes. Na página do projeto, relações e status continuam vindo do conteúdo autoritativo. Elementos hoje planejados não se tornam implementados por ganharem uma maquete polida [S2, S3].

**Sinal visual mínimo:** dois ou três níveis horizontais e uma estrutura de passagem. **Evitar:** fachadas repetitivas, dezenas de janelas individuais e cenário hospitalar literal.

### 6.2 LimnoPulse · 02 · região aquática

Silhueta: bacia irregular integrada ao terreno, com margem assimétrica e uma pequena estrutura lateral. A água participa da forma da região; não é um disco dentro de uma praça quadrada.

Usar poucos instrumentos estilizados, estação marginal e marcas de observação. A quantidade de boias serve à composição; não representa inventário real. As categorias de coleta e análise não autorizam afirmar uma frota instalada, localização ou operação em tempo real.

A superfície de água funciona parada, com variação discreta de material e linhas estáticas. Não introduzir reflexão de tela, simulação de ondas ou shader dependente de tempo contínuo.

**Sinal visual mínimo:** contorno de água irregular, contraste margem/água e instrumentos legíveis. **Evitar:** cenário turístico, oceano ocupando o Atlas inteiro e sensores em cada ponto da margem.

### 6.3 Infrastructure · 03 · região computacional

Silhueta: três nós identificáveis, organizados sobre um terreno mais angular, com infraestrutura compartilhada reconhecível dentro da região.

Preservar a leitura de cluster sintético. É permitido desenhar ligações locais entre nós e camada compartilhada, sem confundi-las com caminhos cartográficos externos. Um pequeno marcador de workload pode aparecer estático, mas não migrar no Atlas.

Não exibir contagens do ambiente municipal, IPs, hostnames, uptime, RTO ou recuperação medida. Failover continua restrito à página do projeto e ao controller existente.

**Sinal visual mínimo:** três volumes de nós separados e uma camada compartilhada mais baixa. **Evitar:** três torres de escritórios ou o Atlas executando uma simulação de infraestrutura.

### 6.4 Detalhe sem desperdício

Investir primeiro em silhueta, proporção, implantação e sombreamento. Adicionar bevels moderados, portas, painéis e pequenos encaixes apenas onde aparecem no tamanho final.

Reutilizar geometria/material; agrupar elementos decorativos por material e região ou usar instancing quando adequado. Não exportar centenas de janelas, LEDs e árvores como meshes independentes sem medir o custo. Não fundir regiões interativas umas às outras nem destruir identificadores usados por detalhes e simulações.

Os assets `detail-*` permanecem intactos nesta fase, salvo correção indispensável de compatibilidade. Reutilizar uma função de construção não autoriza alterar silenciosamente seu comportamento em todas as cenas.

## 7. Cor, luz e material

Os valores abaixo são pontos de partida autorais, não cores extraídas com precisão da imagem:

| Token | Valor inicial | Aplicação |
|---|---|---|
| `background` | `#050A11` | Página/ambiente do Atlas |
| `terrain` | `#101E2B` | Terreno baixo |
| `terrainRaised` | `#203445` | Elevações e bordas |
| `contour` | `#365165` | Cartografia decorativa, opacidade reduzida |
| `textPrimary` | `#EAF2F8` | Nomes e conteúdo essencial |
| `textSecondary` | `#B8C8D8` | Descritores e instruções |
| `cnesdataAccent` | `#78DCCE` | Região de dados |
| `limnopulseAccent` | `#8DCAFF` | Água/observação |
| `infrastructureAccent` | `#C4B8F7` | Cluster |
| `focus` | `#F4E5A6` | Foco de teclado, independente da seleção |

A cor da região identifica o projeto, não saúde operacional. Cyan não significa online; roxo não significa degraded. Vermelho não entra no Atlas para sugerir falha de produção.

Reutilizar a fonte e hierarquia editorial existentes; não adicionar webfont por causa da prancha. Materiais predominantemente foscos, reflexo discreto e emissividade localizada. A luz principal e o preenchimento devem expor as formas mesmo sem glow.

**Padrão desta revisão:** sem pós-processamento e sem sombras dinâmicas obrigatórias no overview. Produzir contato com geometria/material simples ou sombreamento estático reutilizado. Poster e runtime usam o mesmo tratamento; não habilitar VSM somente no poster do overview.

Sombras físicas futuras são possíveis com evidência de benefício e orçamento, mas não são necessárias para aceitar esta proposta. Essa decisão se aplica à composição do overview, não obriga reprocessar outras cenas do kit.

## 8. Layout desktop, mobile e Home

### 8.1 Desktop

A composição é triangular e assimétrica: CnesData na região superior esquerda, LimnoPulse à direita, Infrastructure abaixo e à esquerda. Não exigir simetria radial. O marcador de origem ocupa uma área de respiro entre eles.

Usar a proporção existente `3:2` como baseline do canvas/poster. A arte ocupa o painel; o cabeçalho não se transforma em outra página de abertura. O título, instrução e mapa devem permanecer próximos.

Preservar os três resumos e ações canônicas existentes como a camada textual do mesmo índice. Não criar outra galeria de cards com screenshots dos assets. Os três cards do painel R03 da prancha são uma prancha de estudos, **não uma nova seção do site**.

### 8.2 Mobile

Recompor, não apenas reduzir. Preservar a proporção `4:5` como baseline do mapa e distribuir as regiões em sequência vertical: CnesData acima, LimnoPulse ao centro/direita, Infrastructure abaixo/esquerda.

Manter todas as regiões identificáveis sem exigir pan, pinça ou scroll interno. O próprio documento continua rolável. Labels não podem virar texto microscópico: nome pelo menos 14 CSS px e alvo clicável de pelo menos 44 × 44 CSS px por política do produto.

Em 320–360 px, remover primeiro descritores não essenciais e adornos; manter os nomes. Se o empilhamento impedir labels externos legíveis, usar três links compactos adjacentes ao mapa com marcadores correspondentes — como alternativa responsiva dos mesmos controles, não um segundo conjunto tabulável.

### 8.3 Breakpoints e coordenadas

Preservar inicialmente os limiares já distintos: Atlas em torno de `700px`; Home em `780px`. Uma eventual unificação exige verificar CSS, `<picture>`, câmera e seleção do layout juntos, não trocar apenas um `matchMedia`.

O contrato visual fornece zonas normalizadas de enquadramento, **não posições Three.js prontas**. O implementador ajusta posições no plano X/Z e câmera ortográfica até atingir a composição. Projeções reais e colisões decidem o layout final; não copiar coordenadas de imagem como coordenadas de mundo.

Não ajustar a câmera pelo bounding box do chão enorme. Calcular o enquadramento a partir dos landmarks e da área útil declarada, reservando espaço para labels. A origem decorativa também não deve definir o zoom.

### 8.4 Home

Reutilizar a mesma identidade e os mesmos modelos. A Home não ganha seleção, orbit, zoom, links por distrito nem painel de arquitetura. O texto/caption pode identificar os três projetos sem duplicar labels pequenos sobre a cena.

Manter conteúdo do hero, header, CTA e demais seções. O painel R04 da imagem demonstra equilíbrio visual entre texto e Atlas; sua copy, navegação e layout editorial completo **não substituem os existentes**.

Se o mesmo poster couber na composição atual, reutilizá-lo. Criar uma variante Home somente quando um enquadramento realmente distinto for necessário e demonstrado; evitar arquivos duplicados por convenção.

## 9. Labels e seleção acessível

### 9.1 Labels cartográficos

Renderizar nome, índice e link em HTML. Modelo recomendado: índice pequeno, nome de peso médio, descritor opcional e leader line discreta apontando ao landmark. Usar proteção escura local suficiente para contraste, em vez de uma caixa grande e opaca sobre o objeto.

Os nomes oficiais permanecem `CnesData`, `LimnoPulse` e `Infrastructure`. A numeração é estável: `01`, `02`, `03`, nessa ordem; não renumerar a cada layout.

Usar o anchor de label do asset em coordenadas locais, transformado pela matriz completa do distrito, incluindo escala/rotação/translação, antes da projeção. Não posicionar a legenda apenas sobre o pivot da base. Poster e runtime partem dos mesmos anchors e da mesma câmera [S9].

Verificar o retângulo real de cada label, não somente seu ponto. Preferir posições autorais seguras a um motor de colisão. Reduzir a amplitude da câmera antes de aceitar legendas recortadas ou sobrepostas; não esconder o único nome de um projeto durante orbit.

Texto normal deve atingir contraste mínimo 4,5:1; estados essenciais não dependem exclusivamente de cor. O alvo de 44px é uma decisão deste produto mais generosa que o mínimo de 24px do SC 2.5.8, sujeito às exceções daquele critério [T1, T2]. Curvas meramente decorativas não precisam ser transformadas em elementos de alto contraste.

### 9.2 Estado e comportamento

| Evento/estado | Apresentação | Navegação/estado persistente |
|---|---|---|
| Inicial | Três regiões legíveis; origem secundária | Sem seleção, salvo fragmento existente |
| Hover de região/link | Borda local e leve realce do landmark | Não muda URL nem seleção |
| Foco do link | Outline HTML de alto contraste + realce local | Não altera fragmento antes de ativar |
| Ativação de label ou região | Região selecionada identificada; resumo correspondente destacado | Mesma ação canônica de seleção por fragmento |
| Seleção A + hover/foco B | A mantém marcador de seleção; B recebe realce transitório distinguível | Seleção continua A até ativação de B |
| Saída do ponteiro/blur | Remove realce transitório | Não apaga seleção |
| Reset view | Retorna câmera ao enquadramento inicial | Não limpa seleção nem histórico |
| View 2D | Restaura poster e labels/summary coerentes | Preserva projeto selecionado |

A seleção deve realçar o contorno da região, não apenas um círculo genérico. Reduzir levemente a intensidade dos outros modelos é opcional; seus nomes e ações não podem perder contraste. Não mover ou levantar fisicamente a região.

Unificar a ativação do canvas com a dos links existentes: ambos selecionam `#district-{id}` e chegam ao mesmo resumo, preservando scroll nativo, histórico e foco. O mapa continua sendo a seleção; o link `Explore …` continua abrindo a página do projeto. Não criar um comportamento de duplo clique, uma câmera cinematográfica ou seleção por simples hover.

Decorativos, água e fundo não interceptam seleção. Limites de hit test pertencem à região correta e não se sobrepõem; um clique no espaço vazio não escolhe o projeto mais próximo. Distinguir drag de clique e preservar `touch-action: pan-y`.

## 10. Movimento e controles de câmera

A cena precisa funcionar completamente parada. Não há rotação automática, ondas infinitas, tráfego de partículas, bobbing das boias nem pulso permanente na origem.

São permitidas transições de realce entre 120–180ms e seleção até 220ms. São valores de apresentação, não métricas dos sistemas. Uma transição terminada deve cessar invalidação e desenhos. Mudanças rápidas de hover substituem a transição anterior; não acumulam filas.

Com `prefers-reduced-motion: reduce`, aplicar os mesmos estados imediatamente. Visibilidade/offscreen suspende qualquer trabalho não essencial; retorno renderiza o estado atual, não todos os frames perdidos.

Preservar orbit limitado e zoom moderado do Atlas quando as legendas permanecerem seguras. A referência inicial é ±15° horizontal, ±5° vertical e zoom 0,9–1,2×; reduzir limites em mobile se necessário. Sem pan, navegação livre ou gestos que capturem scroll vertical da página. Home não recebe esses controles.

## 11. Arquitetura de implementação

### 11.1 Fronteiras que devem continuar claras

```text
Conteúdo de projeto / evidências / status
        └── Astro HTML + links + resumos

Fonte visual autoral, leve e sem Three.js
        ├── Geração dos assets + posters + anchors/câmeras
        └── Metadados consumidos pelo launcher/markup

Controller existente
        ├── Projeção HTML da seleção
        └── Renderer opcional → apresentação do mesmo estado
```

Não inserir fatos de projeto em arquivos de modelagem. Não importar Three.js, R3F, fábrica de terrenos ou GLTFLoader por um módulo de metadados usado no HTML inicial. Verificar o bundle emitido e as requisições reais.

### 11.2 Uma composição compartilhada de verdade

O harness de posters e o runtime devem usar a mesma função de montagem do mundo visual. Ela recebe modelos já carregados, layout, aparência e parâmetros do ambiente. Não deve buscar conteúdo de projeto, criar estado de navegação ou decidir status.

Uma evolução pequena pode usar:

- `src/content/scenes/atlas-authoring.json`: paleta, seed/curvas autorais, layouts, limites úteis e regras visuais simples.
- `src/features/explorer/scene/atlas-world.mjs`: fábrica ESM compartilhada de ambiente/composição, com JSDoc; sem dependência de DOM, React ou `generated.json`.
- `scripts/assets/scenes.mjs`: continua contendo ou importando as fábricas de landmarks para exportação.
- `src/features/explorer/scene/composition.ts`: integra a fábrica comum aos modelos carregados em runtime.

Esses nomes são sugestões de localização, não autorização para criar uma framework de cenas. Um módulo pequeno equivalente é suficiente. O formato `.mjs` proposto permite que o harness HTML existente importe a mesma implementação sem presumir transpilation de TypeScript no navegador.

**Evitar ciclo de geração:** a fonte autoral não importa `generated.json`; a fábrica de mundo recebe suas dependências por argumento. O gerador calcula câmera/anchors e grava o resultado. Runtime lê o resultado; não recalcula uma câmera diferente pelo bounding box a cada carregamento.

Não construir todas as maquetes proceduralmente a cada visita. As fábricas detalhadas continuam build-time; runtime carrega os GLBs. O ambiente pode ser composto de geometria pequena determinística, preparada uma vez por layout, dentro do orçamento. Não gerar um heightfield complexo por frame.

### 11.3 Pipeline de assets

```text
Fonte autoral + fábricas de landmarks
 → exportar GLBs
 → recarregar os GLBs exportados
 → aplicar composição e aparência compartilhadas
 → enquadrar a área útil + reservar labels
 → renderizar posters desktop/mobile
 → gravar bounds, anchors, câmeras e metadados
 → validar contratos e inspecionar lado a lado com runtime
```

Garantir objetos finitos, pivot consistente, Y-up e unidades ilustrativas. Reutilizar IDs existentes. Anchors de seleção/label são metadados de apresentação; `componentId` e `simulationId` só permanecem onde já têm significado no conteúdo/controller.

Não alterar manualmente somente `generated.json` ou um WebP. Fonte, GLBs afetados, posters e metadados devem ser coerentes no mesmo changeset. Geração parcial não pode restaurar assets aposentados nem apagar entradas de detalhe não relacionadas.

### 11.4 Áreas do repositório afetadas

| Arquivo/área | Mudança prevista |
|---|---|
| `scripts/assets/scenes.mjs` | Novas silhuetas de overview, terreno/origem ou import das fábricas correspondentes |
| `scripts/assets/harness.html` | Usar composição/aparência comum e enquadramento por área útil |
| `scripts/assets/generate.mjs` | Ajustes mínimos para o novo manifest e geração parcial |
| `src/content/scenes/{index.ts,types.ts,generated.json}` | Metadados e anchors; manter API compatível quando possível |
| `src/features/explorer/scene/composition.ts` | Novo ambiente, carregamento e transforms |
| `src/features/explorer/scene/renderer.tsx` | Contorno regional, labels projetados, realce transitório e limites seguros |
| `src/features/explorer/observatory-client.ts` | Paridade entre ativação HTML/canvas e restauração de fallback |
| `src/features/explorer/observatory.css` | Labels cartográficos, estados e composição responsiva |
| `src/pages/explore/index.astro` | Markup mínimo para labels/nota; preservar textos e destinos |
| `src/pages/index.astro` e preview existente | Reaproveitar o novo overview; sem controles de distrito |
| `public/assets/{scenes,posters}` | Somente exports afetados; nenhuma prancha conceitual como asset de produção |
| Testes existentes de scene assets, Atlas e Home | Novos asserts focados em contratos que mudam |

Verificar paths e símbolos antes de editar: a base pode avançar. Não recriar componentes já eliminados pela SA-07 e não renomear `observatory-*` apenas para padronizar nomes.

## 12. Paridade poster ↔ WebGL

O poster é o primeiro frame da mesma direção visual, não uma ilustração gerada independente sobre a qual aparece uma cena simplificada.

Compartilhar modelos, transformações, câmera inicial, terreno, contornos, origem, material, exposição e política de sombras. Não existe um fundo desenhado somente em CSS quando a câmera 3D muda; cartografia pertencente ao mundo acompanha sua projeção.

Manter labels essenciais fora do raster. O HTML pode ser projetado na posição inicial com os mesmos anchors. O poster permanece visível até o primeiro frame completo de todos os elementos centrais, incluindo uma seleção inicial por fragmento.

Critérios de comparação: composição e silhuetas equivalentes, nenhuma troca aparente de fundo e diferença inicial de anchors de até 2 CSS px no mesmo viewport. Antialiasing, compressão WebP e diferenças de GPU impedem exigir igualdade de pixels entre renderizações.

Ao mudar breakpoint, aplicar ambiente, posições, câmera e anchors como um único layout coerente. Reusar ou descartar a geometria anterior de forma explícita; nenhuma recriação por evento de pointermove. Se surgirem assets assíncronos específicos de layout, usar cancelamento/token de geração e ignorar resultados atrasados.

## 13. Carregamento, fallback e ciclo de vida

Preservar HTML e poster no carregamento inicial. Home continua esperando carregamento da página, interseção real, documento visível e oportunidade ociosa. Não antecipar requests de modelos por importar o contrato visual.

No Atlas, ativação automática permanece condicionada à capacidade e às políticas existentes. Não criar uma etapa obrigatória `Enable 3D`. Preservar a deadline única de 15 segundos como teto de falha, não como meta de desempenho.

Sem JavaScript, WebGL2, import, modelo central ou contexto gráfico, os três nomes, resumos e links continuam disponíveis. `Save-Data` explícito mantém a apresentação 2D. Ausência de APIs opcionais não implica incapacidade do dispositivo.

`View 2D` preserva seleção, restaura posições HTML e não relança o renderer automaticamente na mesma visita. Mover foco somente se o elemento focado desaparecer. Em teardown: abortar pendências, rejeitar resultados atrasados, remover listeners/observers e liberar recursos pertencentes ao mount exatamente uma vez.

Recursos compartilhados precisam de ownership claro. Não destruir um material ainda usado por outro mount, nem modificar in-place um material compartilhado por três regiões para realçar apenas uma. Preferir variações pré-criadas por região e reuso controlado.

No retorno por bfcache, a navegação deve funcionar sem listeners duplicados; manter o retorno em 2D existente é aceitável. Não adicionar um gerenciador global de retries ou uma canvas persistente entre rotas.

## 14. Orçamento e medição

Os números abaixo são **orçamentos propostos**, não capacidade demonstrada do novo design nem limites oficiais de Three.js.

| Item | Meta inicial | Política |
|---|---:|---|
| Poster desktop 1200×800 | até 220.000 bytes | Revisar composição/encoding acima disso |
| Poster mobile 720×900 | até 150.000 bytes | Idem; não carregar ambos sem necessidade |
| GLBs + texturas externos ao JS necessários ao overview | até 700.000 bytes brutos por variante | Gate da entrega, salvo revisão explícita de orçamento |
| Geometria visível | até 100.000 triângulos | Meta de otimização e comparação |
| Draw calls por frame final do overview | até 150 | Meta, medida após carregamento e durante seleção |
| Trabalho de desenho em repouso | zero depois de estabilizar | Gate funcional |
| Novos requests de detalhe/simulação no Atlas ou Home | zero | Gate funcional |
| Novas texturas remotas/fontes/runtime de outra engine | zero | Gate de escopo |

O orçamento de modelos inclui o ambiente caso ele seja exportado como GLB; se o ambiente for geometria descrita em JS/JSON, seu tamanho e custo aparecem na medição do JS, não somem do relatório. Não deduzir uso de memória GPU do tamanho comprimido dos arquivos.

Medir baseline e candidato **na mesma máquina, versão de browser, configuração de build e perfil**, sequencialmente: 1440×900 e 390×844, cache frio, 10 Mbps down/1 Mbps up, 40ms de latência, CPU ×4; três visitas por viewport. Usar a metodologia existente como ponto de partida, sem tratar variação pequena como regressão causal.

Registrar HTML/CTA visíveis, poster carregado, primeira cena completa, JS transferido/descomprimido quando disponível, bytes de modelos, long tasks, `renderer.info.render.calls`, triângulos e draws em uma janela ociosa de dois segundos. Contagem acumulada de chamadas GL de uma visita não é draw calls por frame [T3].

Uma piora repetida maior que 20% no tempo até a cena completa ou no total de long tasks dispara revisão e justificativa antes de merge. Não reprovar por uma visita isolada. Não publicar esses tempos como métricas dos projetos retratados.

## 15. Verificação focada

Reutilizar as suítes do repositório; não criar infraestrutura de testes genérica. O trabalho demanda novas verificações somente onde há novos contratos.

| Verificação | Evidência esperada |
|---|---|
| Registro e rotas | Exatamente três IDs e seus destinos corretos; origem sem ação |
| Geração de assets | GLBs carregam; bounds/transforms/anchors finitos; geração parcial preserva detalhes |
| Identidade visual | CnesData em camadas, LimnoPulse aquático irregular, Infrastructure com três nós |
| Fonte comum | Poster/runtime compartilham composição inicial; anchors dentro da tolerância |
| Labels | Sem colisão ou corte nos limites de câmera e nos viewports-alvo |
| Interação | Hover não navega; foco visível; canvas e HTML ativam a mesma seleção |
| Histórico | Fragmentos, Back/Forward e Reset mantêm significado |
| Fallback | No-JS, WebGL indisponível, falha de modelo, timeout e contexto perdido preservam os links |
| Home | Um CTA de descoberta; nenhum seletor de distrito ou request de detalhe |
| Ciclo de vida | Sem desenhos em repouso; recursos e listeners liberados; resultados atrasados ignorados |
| Escopo | Currículo, CNAME, domínio, conteúdo e evidências não mudam |

Capturar o Atlas em 1440×900 e 390×844, nos estados inicial/selecionado/2D; Home em desktop/mobile. Adicionar inspeção leve em 360px, 768px, 1920px e nas fronteiras 700/701 e 779/780. Não é necessário cruzar todo cenário com todos os tamanhos.

A avaliação visual deve verificar três questões simples: o território parece contínuo? Cada projeto é reconhecível pela forma? Os nomes são mais fáceis de ler que os adornos? Não substituir essa inspeção por apenas um teste de screenshot que aceita qualquer imagem atualizada.

## 16. Sequência de entrega sugerida

**Fatia 1 — composição e ambiente.** Produzir um blockout com volumes simples, superfície contínua, três regiões e origem discreta; gerar desktop/mobile no pipeline real. Validar composição antes de investir em microdetalhes.

**Fatia 2 — landmarks e paridade.** Redesenhar os três assets de overview, ajustar materiais/contato e concluir a montagem compartilhada. Comparar poster e primeiro frame de runtime.

**Fatia 3 — interação e labels.** Aplicar labels cartográficos, anchors transformados, contornos regionais e estados de hover/foco/seleção, mantendo navegação.

**Fatia 4 — Home e release.** Reutilizar o overview na Home, validar fallback/responsividade/performance e anexar a evidência mínima ao PR.

As fatias são propostas de escopo, não issues já criadas nem autorização para publicar. Paralelismo é apropriado para os três landmarks depois de fixar contratos de escala/pivot/anchors. Composição, manifest e wiring de renderer têm um único responsável para evitar fontes conflitantes.

Antes de implementar, revisar esta spec. Durante a implementação, o único checkpoint extra de direção de arte é o blockout desktop/mobile; refinamentos pequenos não exigem um processo de aprovação interminável.

## 17. Critérios finais de aceitação

A revisão é aceitável quando:

1. Há um território visualmente contínuo com exatamente três regiões de formas distintas, sem bases quadradas repetidas como organizador principal.
2. O fundo comunica cartografia técnica abstrata, sem topologia entre projetos, geografia real ou catálogo de regiões vazias.
3. A origem é secundária, decorativa e não parece um quarto sistema.
4. Os três nomes e destinos permanecem utilizáveis com teclado, toque, no-JS e fallback.
5. Labels não colidem nem desaparecem nos enquadramentos e limites autorizados; os alvos móveis respeitam a política de 44px.
6. Poster e cena inicial compartilham composição, aparência, anchors e câmera; não há salto para um estilo visual inferior após o carregamento.
7. A Home reutiliza o mapa sem adquirir responsabilidades de Atlas ou de System View.
8. O estado continua nos controllers existentes; nenhum efeito visual inventa status, fluxo, simulação ou evidência.
9. Geração completa/parcial permanece coerente, não revive assets aposentados e não altera detalhes fora do escopo.
10. Testes localizados e medição comparável sustentam os contratos e o orçamento; não há renderização contínua ociosa.

## 18. Referências deste pacote e limitações

`references/concept-board.png` é a prancha gerada na conversa anterior. É referência de direção de arte e possui limites conhecidos: vegetação excessiva, labels muito pequenos quando copiados literalmente, CnesData ainda próximo de campus e navegação da Home divergente. `VISUAL-REFERENCE-GUIDE.md` torna essas correções explícitas.

Os SVGs em `references/annotated/` contêm **anotações vetoriais editáveis sobre a imagem raster existente**. Não são modelos 3D, curvas topográficas vetorizadas nem maquetes funcionais. O JSON fornece contratos autorais e regiões de referência; não oferece poses Three.js calibradas.

Não foram produzidos GLBs novos nesta etapa. Eles devem ser gerados durante a implementação a partir das fontes procedurais. O pacote não foi enviado ao GitHub nem aplicado ao deployment.

## 19. Fontes auditáveis

Todas as referências de repositório abaixo são fixadas na base `773022dee346f9e614b4b227aaf1b38fa721ec1c`. Documentos históricos neles contidos continuam históricos. Fontes públicas consultadas em 12/09/2026.

- **[S1] Base / SA-07:** https://github.com/VINIClUS/vinicius-santana-career-site/commit/773022dee346f9e614b4b227aaf1b38fa721ec1c
- **[S2] Spec anterior preservada:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/docs/superpowers/specs/2026-09-11-systems-atlas-navigation-project-experience-spec-v2.md
- **[S3] Validação SA-07:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/docs/design/sa-07/validation.md
- **[S4] Composição runtime:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/src/features/explorer/scene/composition.ts
- **[S5] Fábricas de assets:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/scripts/assets/scenes.mjs
- **[S6] Harness de geração:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/scripts/assets/harness.html
- **[S7] Controller/launcher do Atlas:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/src/features/explorer/observatory-client.ts
- **[S8] Home:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/src/pages/index.astro
- **[S9] Tipos e anchors:** https://github.com/VINIClUS/vinicius-santana-career-site/blob/773022dee346f9e614b4b227aaf1b38fa721ec1c/src/content/scenes/types.ts
- **[S10] Atlas público:** https://dev.vinisantana.com/explore/
- **[T1] W3C, contraste mínimo:** https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
- **[T2] W3C, tamanho mínimo do alvo:** https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html
- **[T3] Three.js, WebGLRenderer / info:** https://threejs.org/docs/pages/WebGLRenderer.html
