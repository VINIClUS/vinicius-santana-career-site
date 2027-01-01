# Movimento: esqueleto, controles e biblioteca

Tudo parte do corpo (`--body ARQUIVO`, com `body_maps.npz` ao lado): as articulações e os pesos vêm da malha e do MPFB.

```sh
avatar/motion/rebuild.sh avatar/work/body/body.blend      # cerca de 3 min; para na primeira falha
```

Sem `--freeze`, o esqueleto provisório vai para `avatar/work/motion/build/skeleton.json` e `data/skeleton.json` não muda; os clipes em `avatar/motion/` são regravados mesmo assim.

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

## Corretivos e cabelo da nuca

Shape keys `cor_*` são dirigidas pela rotação dos ossos. A tabela fica em `avatar/data/correctives.json` (12 chaves) e as formas em `correctives.npz`. O `body.blend` continua congelado sem elas: `rig.py` chama `correctives.apply()` antes de criar os drivers, e recusa uma chave `cor_` sem entrada. `retarget.py` grava o peso por quadro em `morphs` no manifesto (o `clip.glb` leva só o esqueleto). A fórmula do peso repete a leitura do driver (`SWING_TWIST_Y`: em X e Z, `2·asin` do componente do balanço); em 81 poses compostas aleatórias a diferença máxima é 0,0005.

Cabelo: `AV_Hair_Locks` segue só o osso `head`. `AV_Hair_Cards` e `AV_Hair_Base` abaixo de z 1,68 m e atrás de y -0,02 recebem os pesos do `AV_Body` no ponto mais próximo da superfície, com passagem de 15 mm para `head`. Com cabeça a ±30° (virar, inclinar, acenar; só no osso `head` e repartido com o pescoço): nenhum vértice da nuca entra mais de 1 mm na pele nem se afasta mais de 2 mm além do repouso (`work/motion/tools/prove_rig.py`). Os clipes foram regravados com os corretivos em 27/12/2026.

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

1. Copie `control.blend` para `avatar/work/motion/authoring/` (o original é sobrescrito) e anime o `AV_Control` numa Action. Em laços, o último quadro repete o primeiro; num clipe de uma só vez (como `wave_right`), use `--once` no passo 2. A cena deve ficar em 30 fps (base 1): o `--bake` recusa outra taxa, e mudar só a taxa muda a velocidade, então reposicione as chaves também.
2. `rig.py -- --bake ARQUIVO.blend --action NOME --id <id>` cria `avatar/motion/<id>/`.
3. Preencha `contacts`, `speed_mps`, `tags` e `loop` no manifesto e rode `motion_check.py --write`.

Clipes animados à mão não são refeitos por `rebuild.sh`: grave de novo quando o corpo mudar.

## Biblioteca e manifesto

```
avatar/motion/<id>/  manifest.json  clip.blend (só AV_Rig)  clip.glb (só animação)  preview.png
```

Os quatro `clip.blend` versionados foram gravados pelo método antigo (`save_as_mainfile`, que guarda caminhos absolutos da máquina e a interface do Blender) e precisam ser regravados. Isso muda o sha256 deles: depois, rode de novo `wardrobe_test.py -- --write`.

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
| `walk_relaxed_inplace` | 40, laço | 100STYLE `Neutral_FW`: o ciclo capturado, na própria cadência e passada (0,942 m/s) | postura da cabeça e dos braços, emenda, altura da pelve, IK de contato dos pés, mãos |
| `idle_relaxed` | 240, laço | Quaternius `Idle_Loop`: pequenos desvios de tronco, cabeça e braços | pose, respiração, troca de apoio, pernas, mãos |
| `wave_right` | 90, uma vez | só a primeira pose do idle | braço, cabeça, peso e dedos: **feito à mão no código** |
| `typing_seated` | 240, laço | Quaternius `Sitting_Idle_Loop`: pequenos desvios de tronco e cabeça | postura sentada, braços por IK, um dedo por tecla |

**Mão relaxada comum** (`relaxed_hand` em `retarget.py`, ângulos achados por `work/motion/tools/hand_fit.py`): MCP 15-30° e PIP 25-40° do indicador ao mínimo, dedos juntos (o mínimo ainda fica ~1 cm afastado), ponta do polegar a 14,5 mm do lado do indicador (pele a pele). Usada na caminhada procedural arquivada, na captura, no idle e no aceno (mais aberta).

**Idle** (ordens da ficha do animador): começa apoiado na perna esquerda, troca de perna duas vezes (juiz 7, ordem 7: a cabeça anda 4-5 cm em cerca de 1,4-1,6 s, com o quadril 4-5 quadros à frente; antes ~8 cm em 0,8 s) e nunca congela; peito, cabeça e braços chegam 3, 5 e 7 quadros depois da pelve (o menor deslocamento lateral em 30 quadros é 1,6 mm); um olhar lento de 7° com os olhos na frente; quatro piscadas. Medido: pelve cerca de 19 mm para o lado da perna de apoio, ombros 1,4° ao contrário (menos que os 25-30 mm da ficha do animador: o juiz pediu menos deslocamento), tornozelos a 260 mm, punhos 30 mm à frente dos ombros, mãos a 26-27 mm da coxa, cotovelos 8°, punho a 5° de reto. **Fora do alvo:** dedos a 14-16° da vertical (pedido 10: chegar a 10 exigia dobrar o punho 17-19° para trás); joelho livre 16-17° (12-15) e queda da pelve 2,6° (4°): as duas metas não cabem juntas com esse pé. O 100STYLE `Neutral_ID` foi baixado e medido antes: fica parado dentro de 1-3 mm por 20 s seguidos, então não há troca de apoio para aproveitar; o movimento pequeno continua sendo o `Idle_Loop` da Quaternius e a troca de apoio é feita no código.

**Aceno (juiz 7, ordem 6):** 3 s. Olhos 3 quadros à frente da cabeça, cabeça inclinada 8°, peito aberto 3,5°, o `smile` de `face.py` inteiro (sobre o rosto neutro, via `face.over`) e duas piscadas. O braço sobe pela lateral; o cotovelo fica cerca de 40° abaixo do ombro (antes 22°: na altura do ombro parecia juramento) e a mão ao lado da cabeça. O antebraço balança cerca de 21° para cada lado, três vezes (ciclo de 16 quadros), com o punho 1-2 quadros atrasado e os dedos depois dele; mão aberta, quase reta, dedos separados. Cotovelo dobra até 137°: o limite macio de 125° foi afrouxado para 140° só em clipes com a tag `gesture` (o limite duro, 145°, não mudou). A UAL 2 não tem aceno e no estilo `Waving` do 100STYLE as mãos não passam do ombro; por isso é autorado.

**Digitação:** dedos arqueados com os nós 11 mm acima do punho, polegares 10 e 25 mm para dentro da borda do teclado (pedido 10-25), palma no mínimo 2,3 mm acima das teclas, erro máximo de toque 1,5 mm, 3 espaços, antebraços rolando até 4,5°, respiração, inclinação para ler, três olhadas para a tela (olhos primeiro), piscadas; uma mão 15 mm mais recuada, cabeça virada ~3,5°, pé esquerdo 70 mm à frente. 22 teclas (tabela com semente fixa). `props.glb` (cadeira, mesa e teclado da Kenney, CC0) está no espaço do personagem. **Falta o `Sitting_Enter`.**

Os pesos das piscadas e do sorriso estão em `morphs` no manifesto, somados à face em repouso (`face.over`), junto com os corretivos.

### A caminhada publicada é a captura

O animador comparou as duas e escolheu a captura inteira (nota 7 contra 5,5). A procedural fica arquivada como `walk_procedural` (`retarget.py --clip walk_procedural`, saída só em `avatar/work/`); o `rebuild.sh` a usa no modo `--raw` como prova de que o verificador reprova um retarget sem ajuste.

Ciclo de `Neutral_FW` (quadros 571-651), escalado só pelo comprimento da perna: 40 quadros, **0,942 m/s** (`speed_mps` no manifesto é a velocidade real da esteira; o site deve usá-la), passada de 1256 mm. Correções sobre a captura, todas em `notes` no manifesto:

- cabeça, pescoço e peito levantados por giros constantes: cabeça 3,6° para baixo (ficha do animador 2-5), pescoço 11° (8-12), peito 2,6° (2-4);
- braços 5,5° para trás e abertos 1°, peito girado um pouco mais contra a pelve: os dois punhos passam atrás do quadril (83 e 33 mm), ombros e pelve em direções opostas;
- emenda do laço suavizada em 6 quadros de cada lado (salto de velocidade de 0,218 para 0,001);
- um tranco de um quadro da própria captura (canela direita, quadro 25) suavizado;
- pelve 32 mm abaixo (o animador pediu subir 12-18 mm a partir de -39; **subiu 8**: acima disso os pés deixam o chão nas pontas do apoio), um pouco mais de saída de calcanhar (4° e 2,5°) e IK das pernas. Tornozelo movido 16 mm em média e 45 mm no máximo; joelho muda 1,8° RMS;
- joelho (toque / resposta à carga / apoio médio): esquerdo 6 / 13 / 7°, direito 6 / 18 / 10° (alvo: carga 14-18, apoio 5-10).

Passa em todos os testes. Dois limites foram afrouxados para marcha real, só em clipes `locomotion`, com o motivo ao lado do número em `motion_check.py`: quadril em extensão 20°, cotovelo a partir de 0°, dedos do pé 45°, dorsiflexão do tornozelo **17°** (o animador sugeriu 15; a captura lê 18 e a versão ajustada 16). O `jitter` ignora o chicote do pé até 6 quadros depois da saída do chão (até 15°/quadro²). As cinco quebras de teste continuam reprovando.

### Diferenças em relação à ficha

Digitação: **fora da ficha** continuam o quadril (~82°, ficha 90-95) e a pronação do antebraço medida no osso (~41°, ficha 70; o resto vai no osso de torção).

Eixo das dobradiças: no andar e no idle, joelho e cotovelo saem do eixo X no máximo 0,7° (limite 2°), medido uma vez na primeira versão; não é teste automático.

## Licenças e créditos

- Quaternius, *Universal Animation Library*: **CC0 1.0**, sem crédito obrigatório. Verificada em 26/12/2026; arquivos vindos de um espelho CC0 (detalhes em `avatar/motion/licences/README.md`).
- 100STYLE (CC BY 4.0): usada em `walk_relaxed_inplace`. Crédito, no manifesto e onde o GLB for publicado: "The 100STYLE Dataset - Ian Mason, Sebastian Starke, Taku Komura (CC BY 4.0), retargeted and modified".
- Kenney, *Furniture Pack* (cadeira, mesa, teclado): **CC0 1.0**, em `avatar/motion/props/`.
- Quaternius, *Universal Animation Library 2* (CC0): conferida, sem aceno, não usada.
- MPFB: pesos CC0. Rigify e MPFB são GPL como código; isso não alcança a animação produzida.
- Proibidas: Mixamo, ActorCore, Bandai-Namco, Rokoko.

## Limites

- Repouso e corpo provisórios; roupas e tênis são os *placeholders* do corpo, e a penetração de roupa não é medida.
- Sem molas nem visemas; piscar e olhar só em `idle_relaxed`, `wave_right` e `typing_seated`. As roupas do `rig.blend` ainda não recebem os corretivos (pele aparece na cava da regata).
- `PITCH`, `KNEE` e `WALK` saíram de uma busca numérica neste corpo; um corpo diferente pode exigir nova busca.
- Os pesos do otimizador do quadril foram ajustados em duas versões do corpo e passaram em mais duas. Um corpo muito diferente pode falhar no `jitter` ou em `joints`.
- `avatar.glb` (só local) tem cerca de 9,7 MB para um limite de 10: os morphs vão só com posições; reduzir ao conjunto web de 30 e separar a cabeça ficam para o empacotamento.
- O `idle` se repete a cada 8 s; piscar e olhar ao vivo devem disfarçar.
- Não testado: taxa de quadros em celular, mistura entre clipes, `--bake` com um clipe animado de verdade (só com ações de teste).
