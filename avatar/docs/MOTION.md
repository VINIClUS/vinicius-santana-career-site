# Movimento: esqueleto, controles e biblioteca

Tudo parte do corpo (`--body ARQUIVO`, com `body_maps.npz` ao lado): as articulações e os pesos vêm da malha e do MPFB.

```sh
avatar/motion/rebuild.sh avatar/work/body/body.blend      # cerca de 3 min; para na primeira falha
```

Use o `body.blend` no lugar em que foi gerado: as texturas têm caminho relativo, e `rig.py` avisa (`MISSING_TEXTURES`) quando elas se perdem. Gera o rig, os dois clipes, as prévias, roda os testes e valida os GLB. **Quando o corpo muda, o hash do esqueleto muda e todos os clipes precisam ser refeitos.**

| Arquivo | Função |
|---|---|
| `avatar/scripts/rig.py` | esqueleto de exportação, pesos, controles Rigify, gravação (*bake*) |
| `avatar/scripts/retarget.py` | retargeting, partes definidas pela receita, escrita do clipe e prévias |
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
- Pesos: os 163 ossos do MPFB são somados nos 63, com no máximo 4 influências. O `jaw` fica sem peso (o morph `jawOpen` move a boca).
- Torção: os ossos `twist` de braço e coxa anulam o giro axial; o do antebraço recebe 55% do giro da mão.
- Malhas reconhecidas pelo nome: `AV_Body` (mapa exato), `AV_Eye_*`, cabelo, sobrancelhas, dentes e língua (cabeça), `AV_Headphones*` (`spine_03`), `AV_Shoe*_L/R` (pé e ponta do pé). As demais recebem os pesos da pele mais próxima.
- **Estado: provisório.** A pose de repouso ainda não é a da ficha (braço 40°, cotovelo 12°, tornozelos a 300 mm). Use `--freeze` quando for.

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
7. Inclua o `<id>` na lista `clips` de `rebuild.sh`.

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
| `balance` | só clipes parados: centro de massa nos 60% centrais dos pés |
| `garment`, `springs` | **ainda não se aplicam** (roupas provisórias, sem molas) |

Clipes de uma só vez (`loop: false`) não passam pelo teste `loop`. O `sliding` usa a mesma definição de contato que o solver, por isso dá zero por construção; `sole_points` é a medida independente. O critério de emenda, os pisos do `jitter` e o uso de malha (no lugar de cápsulas) na autocolisão são interpretações nossas da ficha.

## GLB e three

`avatar/work/motion/build/avatar.glb` leva malha, esqueleto e *idle*; cada `clip.glb` leva só o esqueleto e um clipe, com os mesmos nomes de nós, e toca num `AnimationMixer` sobre o personagem.

```sh
node avatar/scripts/validate_glb.mjs avatar.glb avatar/motion/*/clip.glb --clips idle_relaxed,walk_relaxed_inplace [--lod 0|1|2]
```

Confere triângulos por LOD (150/60/15 mil), um só esqueleto (nomes, ordem, hierarquia, repouso), ausência de `WEIGHTS_1`, clipes presentes e em laço, `NaN`, altura e tamanho. `--animation-only` valida um clipe sozinho. O exportador ordena as juntas por nome, em profundidade (`joint_order` no `skeleton.json`).

## Clipes atuais

**O que vem da biblioteca e o que é da receita.** Deve ser avaliado, porque a ficha não aceita movimento de base feito à mão.

| | `walk_relaxed_inplace` (34 quadros, 1,13 s) | `idle_relaxed` (240 quadros, 8 s) |
|---|---|---|
| Fonte | Quaternius `Walk_Loop` | Quaternius `Idle_Loop`, 3 ciclos |
| Vem da fonte (reescalado) | giro de pelve, peito e cabeça; balanço de braços e cotovelo; arco de altura do pé no balanço | pequenos desvios de tronco, cabeça e braços |
| Definido em `retarget.py` | inclinação do pé (`PITCH`), dedos do pé, curva do joelho (`KNEE`), balanço lateral (senoide) e altura da pelve (otimizador), trajeto do pé no chão, dedos da mão | pose, respiração, troca de apoio, deriva da cabeça, pernas e dedos |

Na prática, as pernas do andar são procedurais. O `Walk_Loop` também gira quadril e peito no mesmo sentido e abaixa o quadril tarde: o giro do quadril foi espelhado e a queda lateral adiantada 9 quadros.

**Diferenças em relação à ficha** (corpo atual):

| Andar | Ficha | Obtido |
|---|---|---|
| Saída do calcanhar | quadro 14 | ~quadro 10 (a perna de trás dobra cedo) |
| Joelho / dorsiflexão no quadro 17 | ~0-10° / 10° | ~49° / ~5° |
| Joelho no toque do calcanhar | 3-5° | ~11° |
| Joelho na resposta à carga / apoio médio | 15° / 5° | 16° / 11° |
| Joelho no desprendimento / pico no balanço | 35-40° / 58-62° | ~44° / 66° |
| Flexão plantar no desprendimento | 18° | ~8° |
| Extensão do quadril | 10-12° | ~8° |
| Oscilação vertical da pelve | 35-40 mm | 27 mm |

| Idle | Ficha | Obtido |
|---|---|---|
| Deslocamento da pelve | 25-35 mm | 30 mm |
| Joelho livre na troca de apoio | 8-12° | ~19° |
| Queda da pelve no lado livre | 3-4° | ~3,5° |
| Respiração | 2 de 4 s | 2 de 4 s |

Andar, cumpridos: 1,20 m/s, passo de 680 mm, pelve ±4,5°, ombros ±6,5° em oposição, cabeça ±1°, braços 19° à frente e 13° atrás, cotovelo 15-30°, pés a 104 mm.

Eixo das dobradiças: no andar e no idle, joelho e cotovelo saem do eixo X no máximo 0,7° (limite da ficha: 2°), medido uma vez; não é um teste automático.

## Licenças e créditos

- Quaternius, *Universal Animation Library*: **CC0 1.0**, sem crédito obrigatório. Verificada em 26/12/2026; arquivos vindos de um espelho CC0 (detalhes em `avatar/motion/licences/README.md`).
- 100STYLE: aprovada (CC BY 4.0) e **não usada**. Se for, o manifesto e esta página precisam de "The 100STYLE Dataset - Ian Mason, Sebastian Starke, Taku Komura (CC BY 4.0), retargeted and modified".
- MPFB: pesos CC0. Rigify e MPFB são GPL como código; isso não alcança a animação produzida.
- Proibidas: Mixamo, ActorCore, Bandai-Namco, Rokoko.

## Limites

- Repouso e corpo provisórios; roupas e tênis são os *placeholders* do corpo, e a penetração de roupa não é medida.
- Sem corretivos (ombro, cotovelo, quadril, joelho, punho), molas, piscar, olhar ou visemas.
- O andar é simétrico nas pernas; a assimetria de 10% está só nos braços.
- Os pesos do otimizador do quadril foram ajustados em duas versões do corpo e passaram em mais duas. Um corpo muito diferente pode falhar no `jitter` ou em `joints`.
- `avatar.glb` (só local) tem cerca de 9,7 MB para um limite de 10: os morphs vão só com posições; reduzir ao conjunto web de 30 e separar a cabeça ficam para o empacotamento.
- O `idle` tem cerca de 240 KB; a meta de 150 KB por clipe depende do empacotamento (glTF Transform, ainda não aplicado).
- O `idle` se repete a cada 8 s; piscar e olhar ao vivo devem disfarçar.
- Não testado: taxa de quadros em celular, mistura entre clipes, `--bake` com um clipe animado de verdade (só com ações de teste).
