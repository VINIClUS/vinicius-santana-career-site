# Movimento: esqueleto, controles e biblioteca

Tudo parte do corpo (`--body ARQUIVO`, com `body_maps.npz` ao lado): as articulações e os pesos vêm da malha e do MPFB.

```sh
avatar/motion/rebuild.sh avatar/work/body/body.blend      # cerca de 3 min; para na primeira falha
```

Use o `body.blend` no lugar em que foi gerado: as texturas têm caminho relativo, e `rig.py` avisa (`MISSING_TEXTURES`) quando elas se perdem. Gera o rig, os quatro clipes, as prévias, roda os testes e valida os GLB. **Quando o corpo muda, o hash do esqueleto muda e todos os clipes precisam ser refeitos.**

| Arquivo | Função |
|---|---|
| `avatar/scripts/rig.py` | esqueleto de exportação, pesos, controles Rigify, gravação (*bake*) |
| `avatar/scripts/retarget.py` | retargeting, partes definidas pela receita, escrita do clipe e prévias |
| `avatar/motion/typing_clip.py` | o clipe de digitação e a montagem dos objetos de cena |
| `avatar/scripts/motion_check.py` | testes medidos na malha deformada |
| `avatar/scripts/validate_glb.mjs` | validação dos GLB com o GLTFLoader do three |
| `avatar/data/skeleton.json` | ossos, hierarquia, matrizes de repouso, ordem das juntas e hash |

## Esqueleto `AV_Rig@1`

63 ossos, nomes no padrão Unreal:

```
root > pelvis > spine_01 > spine_02 > spine_03 > neck_01 > neck_02 > head > jaw, eye_l, eye_r
spine_03 > clavicle_x > upperarm_x > upperarm_twist_01_x
                        upperarm_x > lowerarm_x > lowerarm_twist_01_x
                                     lowerarm_x > hand_x > thumb|index|middle|ring|pinky _01 > _02 > _03
pelvis > thigh_x > thigh_twist_01_x ; thigh_x > calf_x > foot_x > ball_x        (x = l, r; l = +X)
```

- Metros, Z para cima, o personagem olha para -Y. O eixo Y do osso aponta para o filho; giro positivo em X é flexão.
- Pesos: vêm dos grupos de vértices de `AV_Body` (os pesos corrigidos pelo módulo do corpo), somados nos 63 ossos, com no máximo 4 influências; roupas usam os mesmos pesos na malha de referência (`body_index.skin_weights`). O `jaw` fica sem peso (o morph `jawOpen` move a boca).
- Torção: os ossos `twist` de braço e coxa anulam o giro axial; o do antebraço recebe 55% do giro da mão.
- Malhas reconhecidas pelo nome: `AV_Body` (grupos de vértices próprios), `AV_Eye_*`, cabelo, sobrancelhas, dentes e língua (cabeça), `AV_Headphones*` (`spine_03`), `AV_Shoe*_L/R` (pé e ponta do pé). As demais recebem os pesos da pele mais próxima.
- **Estado: congelado, release 1.0, hash `93918b2c02a76d19`** (corpo 2.1.0, `body.blend` `ef07e24e`). Repouso medido no esqueleto: braço 39,9°, cotovelo 12,0°, tornozelos a 299,5 mm. Refaça com `rebuild.sh avatar/work/body/body.blend --freeze`.

## Corretivos (ganchos para o módulo do corpo)

Shape keys `cor_*` são dirigidas pela rotação dos ossos. A tabela fica em `avatar/data/correctives.json`: `{"cor_nome": {"bone": "lowerarm_l", "axis": "X", "start": 20, "full": 120}}` (peso 0 em `start`, 1 em `full`, linear; rotação local separada em torção no eixo do osso e balanço). `rig.py` cria os drivers e recusa uma chave `cor_` sem entrada; `retarget.py` grava o peso por quadro de cada clipe em `morphs` no manifesto (o `clip.glb` leva só o esqueleto). **Ainda não testado com uma chave real:** o corpo não tem nenhuma.

## Controles (Rigify)

```sh
avatar/scripts/blender.sh --python avatar/scripts/rig.py -- --control
```

Cria `avatar/work/motion/build/control.blend` com `AV_Control` (metarig do MPFB ajustado às juntas do `AV_Rig`, sem rosto, sem esticar IK) e `AV_Rig` seguindo os controles. O comando também anima os controles, grava no esqueleto e compara: a diferença fica abaixo de 0,1 mm e 0,1°. A coluna do Rigify estica um pouco, por isso a gravação inclui pequenas translações de ossos. O Rigify nunca é exportado. Não há controles de mandíbula, olhos ou alvo do olhar.

## Como adicionar um clipe

### A partir de uma biblioteca

1. Confira a licença na fonte primária e salve o texto em `avatar/motion/licences/`.
2. Fonte nova: crie `avatar/motion/maps/<fonte>.json` (URL, sha256 de cada arquivo, licença, crédito e tabela de ossos). O arquivo bruto é baixado para `avatar/work/` e nunca entra no repositório.
3. Acrescente uma entrada em `CLIPS` de `retarget.py`. O nome segue `<ação>_<estilo>[_inplace|_rm][_l|_r]` e não muda depois.
4. Um tipo novo de movimento precisa de uma função `build_<tipo>`: a base vem do clipe; a função ajusta amplitude e postura, coloca os pés por IK e soma camadas (respiração, apoio). O que ela definir sem vir do clipe precisa aparecer aqui e no manifesto.
5. Rode `retarget.py --clip <id> --preview`, depois `motion_check.py --write --clip avatar/motion/<id>`.
6. Olhe as tiras em `avatar/work/motion/preview/`. Os testes não enxergam tudo: o primeiro andar passou com quadril e ombros girando juntos.
7. Inclua o `<id>` na lista `looped` (laço) ou `clips` de `rebuild.sh`.

`retarget.py --clip walk_relaxed_inplace --raw` faz o retargeting sem correções. Ele **precisa falhar** nos testes.

### Animado à mão

1. Copie `control.blend` para `avatar/work/motion/authoring/` (o original é sobrescrito) e anime o `AV_Control` numa Action. Em laços, o último quadro repete o primeiro; num clipe de uma só vez (como `wave_right`), use `--once` no passo 2.
2. `rig.py -- --bake ARQUIVO.blend --action NOME --id <id>` cria `avatar/motion/<id>/`.
3. Preencha `contacts`, `speed_mps`, `tags` e `loop` no manifesto e rode `motion_check.py --write`.

Clipes animados à mão não são refeitos por `rebuild.sh`: grave de novo quando o corpo mudar.

## Biblioteca e manifesto

```
avatar/motion/<id>/  manifest.json  clip.blend (só AV_Rig)  clip.glb (só animação)  preview.png
```

| Campo | Significado |
|---|---|
| `id`, `version`, `skeleton`, `skeleton_hash` | identificação e esqueleto exigido |
| `fps`, `frames`, `loop`, `root_motion`, `speed_mps` | tempo; a chave `frames` repete a chave 0; velocidade da esteira |
| `contacts` | intervalos de apoio por pé, inclusivos (`from` maior que `to` dá a volta) |
| `source` | nome, URL, arquivos com sha256, licença, texto, crédito e a indicação de que foi modificado |
| `phase0`, `secondary`, `props`, `notes`, `tags`, `checks` | fase inicial, movimento secundário, objetos, medidas do solver e resultado dos testes |

## Testes

`motion_check.py` não compartilha código com o solver. `--self-test` exige que um clipe limpo passe e que cinco defeitos plantados (chão, deslize, pico, laço, mão dentro do quadril) falhem.

| Teste | Passa quando |
|---|---|
| `loop` | primeiro = último (0,1°, 0,5 mm); a aceleração na emenda excede a vizinha em no máximo 5% do pico de velocidade |
| `sliding` | vértices da sola que tocam o chão, menos a esteira: até 2 mm por quadro e 8 mm por apoio |
| `sole_points` | cada vértice da sola, seguido enquanto está no chão (até 2 mm): os mesmos 2 e 8 mm |
| `belt_speed` | medida = declarada, ±0,02 m/s |
| `ground` | sola entre -2 e +3 mm no apoio, nunca abaixo de -3; sempre há um pé apoiado |
| `joints` | ângulos anatômicos dentro da coluna "usado" e do limite rígido da ficha; **clavículas e polegares não são medidos** |
| `jitter` | nenhum quadro acima de 3x a mediana local **e** acima de 6 mm/f² ou 4°/f² |
| `self_collision` | antebraço e mão até 3 mm dentro de tronco e coxas |
| `balance` | só clipes parados em pé: centro de massa nos 60% centrais dos pés |
| `keys`, `wrists`, `seat`, `props` | só digitação: ponta do dedo a até 2 mm da malha do teclado em cada toque; punho e antebraço nunca abaixo do tampo; coxas a ±5 mm do assento; corpo sem atravessar mesa nem cadeira (além do apoio no assento), medido no quadro 0 |
| `garment`, `springs` | **ainda não se aplicam** (roupas provisórias, sem molas) |

No clipe de digitação o `jitter` ignora os dedos (um toque de tecla é um evento de um quadro; `keys` cobre os dedos). Clipes de uma só vez (`loop: false`) não passam pelo teste `loop`. O `sliding` usa a mesma definição de contato que o solver, por isso dá zero por construção; `sole_points` é a medida independente. O critério de emenda, os pisos do `jitter` e o uso de malha (no lugar de cápsulas) na autocolisão são interpretações nossas da ficha.

## GLB e three

`avatar/work/motion/build/avatar.glb` leva malha, esqueleto e *idle*; cada `clip.glb` leva só o esqueleto e um clipe, com os mesmos nomes de nós, e toca num `AnimationMixer` sobre o personagem.

```sh
node avatar/scripts/validate_glb.mjs avatar.glb avatar/motion/*/clip.glb --clips idle_relaxed,walk_relaxed_inplace,typing_seated,wave_right --loop idle_relaxed,walk_relaxed_inplace,typing_seated [--lod 0|1|2]
```

Confere triângulos por LOD (150/60/15 mil), um só esqueleto (nomes, ordem, hierarquia, repouso), ausência de `WEIGHTS_1`, clipes presentes e em laço, `NaN`, altura e tamanho. `--animation-only` valida um clipe sozinho. O exportador ordena as juntas por nome, em profundidade (`joint_order` no `skeleton.json`).

## Clipes atuais

Medidos no corpo 2.1.0 (esqueleto `93918b2c`). **O que vem da biblioteca e o que é da receita:** a ficha não aceita movimento de base feito à mão.

| Clipe | Quadros | Vem da fonte | Definido no código |
|---|---|---|---|
| `walk_relaxed_inplace` | 34, laço | Quaternius `Walk_Loop`: giro de pelve, peito e cabeça; balanço dos braços; arco do pé | pernas e pés (procedurais), balanço e altura da pelve, mãos |
| `idle_relaxed` | 240, laço | Quaternius `Idle_Loop`: pequenos desvios de tronco, cabeça e braços | pose, respiração, troca de apoio, pernas, mãos |
| `wave_right` | 75, uma vez | só a primeira pose do idle | braço, cabeça, peso e dedos: **feito à mão no código** |
| `typing_seated` | 240, laço | Quaternius `Sitting_Idle_Loop`: pequenos desvios de tronco e cabeça | postura sentada, braços por IK, um dedo por tecla |

`wave_right` começa e termina no quadro 0 do idle. Medido (ficha): mergulho da mão 14 mm nos quadros 4-9 (20), centro da mão a 1,61-1,68 m nos balanços (1,65-1,70), ombro abduzido 53-60° (55-65), cotovelo 92-118° (95-110 ±14), peso 12 mm para o pé esquerdo (10-15). **Falta a antecipação dos olhos** (quadros 0-4). A Universal Animation Library 2 não tem aceno, e no estilo `Waving` do 100STYLE as mãos não passam do ombro; por isso é autorado. O sorriso (0,35 a partir do quadro 8) está em `notes.morphs` do manifesto, não no GLB.

`typing_seated` usa uma tabela de teclas com semente fixa (rajadas de 5 a 9, uma pausa de leitura, barra de espaço pelo polegar, um Enter). Os objetos (`props.glb`: cadeira, mesa e teclado da Kenney, CC0) estão no espaço do personagem. O teclado é um bloco liso, sem teclas separadas: a placa em cunha do modelo foi nivelada na altura das teclas e alargada em profundidade, a mesa foi deslocada 10 cm para o lado e o tampo afinado por baixo para os joelhos caberem. Os testes `keys` e `props` medem contra essas malhas. **Falta o `Sitting_Enter`** (passagem de em pé para sentado), que depende de decidir onde a cadeira fica em relação ao personagem em pé.

### Caminhada do 100STYLE: testada e recusada

`walk_mocap_trial` (`retarget.py --clip walk_mocap_trial`, saída só em `avatar/work/`) usa um ciclo limpo de `Neutral_FW` (quadros 571-651, 0,93 m/s).

| Joelho (ficha) | captura crua, na velocidade dela | esticada para 1,20 m/s e ajustada |
|---|---|---|
| f0 / f4 / f10 (3-5 / 15 / 5°) | ~2 / 14 / 12° | 13 / 22 / 18° |
| f21 / pico (35-40 / 58-62°) | ~31 / 65° | 20 / 65° |

A captura em si está perto da ficha. Os problemas (joelho dobrado no apoio, tranco no toque do pé, falhas em `loop`, `sole_points`, `joints`, `jitter`) vieram de esticá-la para 1,20 m/s e da nossa adaptação de pés e pelve. A comparação não é de esforço igual: a caminhada procedural passou por várias buscas numéricas longas, a captura por poucos ajustes manuais e uma pequena grade. Um site que aceite ~0,93 m/s, ou mais tempo de ajuste, pode mudar o resultado.

### Diferenças em relação à ficha

| Andar | Ficha | Antes | Atual |
|---|---|---|---|
| Joelho no toque / resposta à carga / apoio médio | 3-5 / 15 / 5° | 11 / 16 / 11° | 7 / 10 / 6° |
| Saída do calcanhar | quadro 14 | 10 | **10** |
| Flexão plantar no desprendimento | 18° | 8° | **11°** |
| Dorsiflexão no quadro 17 | 10° | 5° | 6° |
| Joelho no desprendimento / pico | 35-40 / 58-62° | 44 / 66° | 41 / 65° |
| Extensão do quadril | 10-12° | 8° | 9° |
| Oscilação vertical | 35-40 mm | 27 mm | 34 mm |

Atrasar a saída do calcanhar e chegar aos 18° sempre produziu tranco no joelho (`jitter`); ficou a melhor versão que passa em todos os testes. **Também fora:** o joelho na resposta à carga piorou em relação à versão anterior (16° para 10°, ficha 15°). Cumpridos: 1,20 m/s, passo de 680 mm, pelve ±4,5°, ombros ±6°, cabeça ±1°, oscilação lateral 35 mm.

Idle: joelho livre 11-12° (ficha 8-12; antes ~19°), deslocamento 30 mm, queda da pelve de 2,7° no código (ficha 3-4°: **abaixo**). Para isso o pé direito foi 75 mm à frente e os tornozelos ficaram a ~335 mm (ficha 300: **fora**). O arquivo caiu de 237 KB para 75 KB: canais constantes ficam com 2 chaves e os demais com as chaves necessárias para a interpolação linear não errar além da tolerância (`reduce_keys`).

Digitação: cotovelo 100°, joelho 90°, punho estendido 11°, MCP 5-13°, toques com erro máximo de 1,9 mm. **Fora da ficha:** quadril 82° (ficha 90-95), antebraço pronado ~41° medido no osso (ficha 70; o resto vai no osso de torção).

Eixo das dobradiças: no andar e no idle, joelho e cotovelo saem do eixo X no máximo 0,7° (limite 2°), medido uma vez na primeira versão; não é teste automático.

## Licenças e créditos

- Quaternius, *Universal Animation Library*: **CC0 1.0**, sem crédito obrigatório. Verificada em 26/12/2026; arquivos vindos de um espelho CC0 (detalhes em `avatar/motion/licences/README.md`).
- 100STYLE (CC BY 4.0): usada só no teste `walk_mocap_trial` e conferida no `Waving`; **nenhum clipe publicado a usa**. Se um for, o manifesto e esta página precisam de "The 100STYLE Dataset - Ian Mason, Sebastian Starke, Taku Komura (CC BY 4.0), retargeted and modified".
- Kenney, *Furniture Pack* (cadeira, mesa, teclado): **CC0 1.0**, em `avatar/motion/props/`.
- Quaternius, *Universal Animation Library 2* (CC0): conferida, sem aceno, não usada.
- MPFB: pesos CC0. Rigify e MPFB são GPL como código; isso não alcança a animação produzida.
- Proibidas: Mixamo, ActorCore, Bandai-Namco, Rokoko.

## Limites

- Repouso e corpo provisórios; roupas e tênis são os *placeholders* do corpo, e a penetração de roupa não é medida.
- Sem corretivos (ombro, cotovelo, quadril, joelho, punho), molas, piscar, olhar ou visemas.
- O andar é simétrico nas pernas; a assimetria de 10% está só nos braços.
- `PITCH`, `KNEE` e `WALK` saíram de uma busca numérica neste corpo; um corpo diferente pode exigir nova busca.
- Os pesos do otimizador do quadril foram ajustados em duas versões do corpo e passaram em mais duas. Um corpo muito diferente pode falhar no `jitter` ou em `joints`.
- `avatar.glb` (só local) tem cerca de 9,7 MB para um limite de 10: os morphs vão só com posições; reduzir ao conjunto web de 30 e separar a cabeça ficam para o empacotamento.
- O `idle` se repete a cada 8 s; piscar e olhar ao vivo devem disfarçar.
- Não testado: taxa de quadros em celular, mistura entre clipes, `--bake` com um clipe animado de verdade (só com ações de teste).
