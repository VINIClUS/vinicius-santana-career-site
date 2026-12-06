# Luzes, movimento e terreno

A nova rodada mantém as maquetes aprovadas e acrescenta luz ciano no gateway, luz quente na estação do LimnoPulse e luz violeta nos racks. Ventiladores giram, as três boias oscilam como conjuntos completos e anéis discretos se movem na água.

O território ganhou relevo baixo contínuo, curvas de nível extraídas da própria malha, bordas inclinadas e 18 árvores agrupadas com poucas pedras. O desktop mantém a composição triangular; o mobile usa a composição vertical. O 00 continua decorativo.

[Comparação interativa](review.html) · [Atlas local](http://localhost:4328/explore/) · [Home local](http://localhost:4328/)

## Evidência visual

- 48 capturas reais em 1440 × 900 e 390 × 844: Atlas 2D/3D, seleção, retorno a 2D, Home 3D e poster sem JavaScript. [Registro](captures.json).
- 4 vídeos reais e 8 frames comparáveis mostram movimento, pausa e retomada pelo teclado. [Registro](recordings.json).
- A página de comparação teve suas 12 combinações verificadas no Chrome: 60 imagens carregadas. Os dois vídeos desktop foram reproduzidos e decodificados sem erro. [Verificação da página](review-ui.json).
- As capturas estáticas usam movimento reduzido para manter a pose autoral do poster. Os vídeos usam a animação normal; não são imagens conceituais.

[Atlas desktop](atlas-3d-panel-1440x900.png) · [Atlas mobile](atlas-3d-panel-390x844.png) · [Home desktop](home-3d-viewport-1440x900.png)

## Comportamento

A animação decorativa é limitada a 24 fps. Atlas e Home têm Pause motion/Resume motion. Movimento reduzido usa pose estática; pausa, aba oculta e cena fora da tela suspendem o agendamento. O primeiro desenho completo continua sendo a pose autoral.

A preferência de movimento agora é atualizada pelos eventos nativos do navegador. A correção foi validada com uma sequência que falhava antes: reprodução normal, pausa, retomada e ativação de movimento reduzido. O botão muda para o estado correto, todos os objetos voltam à pose autoral e não há novos desenhos ou solicitações de frame na janela de repouso. O teste evita snapshots de tracing e leituras de estilo durante a observação, pois eles mascaravam a falha.

A navegação por links/canvas mantém fragmento, histórico, scroll e foco no resumo. Uma disputa de foco encontrada durante os testes foi corrigida: um evento atrasado de fragmento respeita o foco que o leitor já moveu para outro controle. Voltar e avançar no histórico focam o resumo do destino uma vez.

## Verificação executada

Revisões independentes de geometria, movimento e foco aprovadas. A versão congelada da entrega passou em 49 testes unitários, typechecks, build de 13 páginas e smoke com 16 verificações de assets. O teste unitário reservado ao build foi executado no smoke. A suíte completa de navegador passou depois da correção de movimento reduzido: 112 casos em dois grupos sequenciais, com um worker e sem retries. Isso inclui os quatro casos do System View integrado. [Resultados e escopo exato](checks.json) · [Regressão da preferência de movimento](checks-post-mql-fix.json) · [Revisão independente](motion-fix-review.md).

As verificações da galeria também passaram: desktop/mobile sem JavaScript, fallback sem WebGL e carregamento do GLB. A porta 4323 estava ocupada por outro preview; uma cópia temporária do verificador alterou somente os quatro literais da porta. Todos os asserts originais foram preservados. [Registro da adaptação](gallery-port.json).

Os testes cobrem teclado, fragmentos e histórico, seleção por canvas e HTML, retorno a 2D, movimento reduzido, no-JS, Save-Data, WebGL indisponível, falhas de import/modelo, deadline única de 15 segundos, cancelamento, resultados atrasados, bfcache e contexto perdido. As 110 verificações de enquadramento incluem 320, 360, 390, 700, 701, 768, 779, 780, 1440 e 1920 px e extremos da câmera. Diferença de posição dos labels entre poster e runtime: 0 CSS px. Diferença máxima dos contornos selecionados: 0,000031 CSS px, abaixo da tolerância de 2 px.

As 48 capturas e os quatro vídeos foram atualizados contra o build corrigido. As capturas aguardam a cena voltar à tela após o scroll antes de fotografar o canvas; o painel desktop selecionado foi conferido pelos pixels. As quatro capturas de seleção inicial por fragmento também foram preservadas da suíte final. A página de revisão reúne os registros visuais, testes, medições e auditoria dos assets.

## Medições e limites

A base original e o candidato corrigido foram medidos sequencialmente, na mesma máquina e Chromium 153, com cache frio, rede 10/1 Mbps, latência de 40 ms, CPU ×4 e três visitas por condição. O candidato passou nas 12 visitas primárias e nos oito diagnósticos separados do renderer. [Comparação completa](comparison.md) · [Dados brutos](candidate/metrics.json).

| Condição | Cena completa na base | Cena completa na revisão | Diferença |
| --- | ---: | ---: | ---: |
| Atlas desktop | 1.128,0 ms | 1.566,2 ms | +38,8% |
| Atlas mobile | 1.103,9 ms | 1.563,7 ms | +41,7% |
| Home desktop | 1.074,5 ms | 1.545,0 ms | +43,8% |
| Home mobile | 1.058,7 ms | 1.616,8 ms | +52,7% |

São medianas; todas as três visitas de cada condição ultrapassaram o gatilho de revisão de 20%. A avaliação independente revisou e aceitou explicitamente esse custo para a apresentação mais rica. Isso não é aprovação numérica do gatilho nem atribuição de toda a diferença a esta rodada: não houve benchmark equivalente do checkpoint rico anterior. Os modelos desta rodada ficaram 2,6% menores que os desse checkpoint.

O HTML/CTA foi observado em layout em aproximadamente 120–126 ms. O FCP da Home aumentou de 340/288 ms para 408/344 ms no desktop/mobile; ele não ficou estável. A carga inicial e a animação contínua geraram mais long tasks. O backend medido foi ANGLE/SwiftShader, por software, com aproximadamente 3,4–12,7 fps nos diagnósticos ativos. A animação é custosa nesse perfil; não houve medição de GPU móvel física ou de consumo de energia. [Avaliação independente e limites](performance-disposition.md).

Os limites de recursos e suspensão passaram:

- 131 chamadas por render e 18.072 triângulos, contra limites de 150 e 100.000.
- Quatro modelos somando 485.724 bytes, abaixo de 700.000; nenhuma textura externa.
- Posters overview de 70.534 bytes desktop e 58.790 bytes mobile, abaixo de 220.000/150.000.
- Zero desenhos nas janelas estabilizadas de pausa, movimento reduzido, aba oculta e cena fora da tela. O teste de aba oculta emula o sinal de ciclo de vida; o offscreen usa scroll e IntersectionObserver reais.
- Zero requests de detalhe ou simulação nas visitas do Atlas e da Home.

## Geração e proveniência

A geração completa e a parcial de `hub` passaram em checkout descartável. Os 22 assets e metadados foram reproduzidos exatamente; a parcial preservou os 19 assets não solicitados byte a byte. Os detalhes permanecem iguais à base original. Nada foi copiado da auditoria para o candidato. [Auditoria](generation.json).

Outra tarefa trabalhou na mesma worktree e criou os commits de System View `16c7e96`, `72e1b93` e `1848ef1`; eles foram preservados. Depois do benchmark, mudaram três páginas de projeto e seu CSS. Atlas/Home HTML, bundles JavaScript, modelos e posters da versão verificada continuam idênticos aos medidos. [Comparação dos arquivos](integration/changes-from-measured.json).

Durante o fechamento, a outra tarefa iniciou novas alterações de testes, script de smoke e labels. Uma tentativa de `npm test` encontrou um novo teste importando `relationKey` antes de sua implementação. Essa falha foi preservada; as edições em andamento não foram modificadas. A validação foi concluída em `/tmp/atlas-v2-final-verification-9ogq64y8`, com os fontes da versão já testada no navegador. O novo build reproduziu seu inventário completo exatamente. A prévia na porta 4328 serve essa cópia congelada. [Escopo, hashes e testes do snapshot](integration/verification-snapshot.json).

O primeiro candidato com falha de preferência de movimento permanece em `candidate-before-mql-fix/`. Tentativas anteriores, interrompidas e afetadas por trabalho concorrente estão registradas em `checks.json`; não foram convertidas em aprovações. Esta rodada Atlas permanece sem commit, PR, merge, push ou deploy. Seus arquivos continuam na worktree `.worktrees/atlas-v2`, com dependências e assets de detalhe preservados no escopo da entrega.
