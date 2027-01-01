# Corpo do avatar (versão 2.1.0, congelada)

Cabeça: `FACE.md`. Este documento cobre tudo abaixo do anel do pescoço e o **contrato do corpo**, do qual dependem cabelo, roupas, rig, fones e movimentos.

## Reconstrução

```bash
# corpo, cabeça e rosto (não precisa do scan, do FaceBuilder nem de fotos)
avatar/scripts/blender.sh --python avatar/scripts/body.py
# testes de deformação e manequim cinza
avatar/scripts/blender.sh --python avatar/scripts/body_pose_test.py
```

Saídas em `avatar/work/body/`: `body.blend`, `body_maps.npz`, `body_weights.npz`, `body_contract.json`. O comando imprime `CONTRACT ... ok` quando os cinco hashes batem com `avatar/data/body_contract.json`.

## Fontes e licenças

| Fonte | Uso | Licença |
|---|---|---|
| MPFB 2.0.18 | topologia, *targets*, esqueleto `default`, pesos | código GPL-3; assets CC0 |
| Blender Studio, *Human Base Meshes* v1.4.1, asset "Body Male - Realistic" (Dan Ulrich) | alvo do ajuste (60% na mistura) | CC0 |
| `trimesh` 5.2.6 (`nricp_amberg`) | ajuste não rígido | MIT |

Scan: `https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip`, 50 643 039 bytes, SHA-256 `811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515`. A licença foi lida dentro do próprio pacote: os metadados do asset dizem `CC0` e autor Dan Ulrich, e o texto README do `.blend` diz "All provided assets are public domain under the CC0 license". A página `blender.org/download/demo-files/` respondeu 403 ao acesso automático, então não foi lida diretamente. O mesmo `.blend` traz o *rig* "Rain" sob CC BY 4.0, que **não é usado**.

O scan fica só em `avatar/work/` (fora do git). O repositório guarda apenas os nossos deslocamentos por vértice.

## Método

`corpo = Etapa A + avatar/data/body_shape.npz` · `cabeça = head_seed.py + head_shape.npz` · `neck_ring.py` une os dois e depois alarga a parte de cima do pescoço (`neck_ring.widen`).

- **Etapa A** (`BODY_MACROS` e `BODY_TARGETS` em `body.py`): só *targets* do MPFB, escalado para 1,80 m.
- **Ajuste ao scan** (`body_shape.py`): esqueleto casado, `nricp_amberg`, altura reproporcionada. Distância ao scan: 4,2 mm (mediana), 9,7 mm (p95).
- **Mistura:** A + 0,6 × (scan − A), sumindo entre z 1,50 e 1,41; mãos e pés mantêm a forma de A; a frente da virilha não recebe o scan.
- **Ajustes:** axila posterior relaxada, virilha neutra, pose de repouso (braço 40°, cotovelo 12°, tornozelos a 300 mm), articulação do joelho 10 mm para trás, linha do trapézio, deltoide, clavícula e coluna do pescoço.
- Os antigos *warps* de corpo e as escalas radiais dos braços saíram. O `body_shape()` antigo sobrevive em `head_seed.py` **apenas como semente da cabeça**, para não mudar o rosto.

Para refazer `body_shape.npz` (precisa do scan e de um Python com numpy, scipy 1.18, trimesh 5.2.6 e rtree):

```bash
B=avatar/scripts/blender.sh; W=$PWD/avatar/work/body/shape
$B --python avatar/scripts/body.py -- --dump-body $W/in.npz
$B <pacote>/human_base_meshes_bundle.blend --python avatar/scripts/scan_export.py -- $W/scan.npz
python avatar/scripts/body_shape.py
$B --python avatar/scripts/body.py -- --freeze
```

## Contrato

Arquivos: `avatar/data/body_contract.json`, `body_index.npz`, `body_shape.npz`.

| Item | Regra |
|---|---|
| Vértices | os 19 158 do MPFB, na ordem original; pele = 0 a 13 379; nunca apagar nem reordenar |
| Subdivisão | lista congelada de 5 258 faces (cabeça, ombros, cotovelos, joelhos, axilas, virilha, nós dos dedos). Os índices da gaiola se mantêm e os pontos novos vêm depois. **Quem usa índices de vértices subdivididos deve reler `body_weights.npz`** (`AV_Body` passou de 24 099 para 25 063 vértices) |
| Pele oculta | máscara congelada (4 271 vértices); `AV_Body_Full` guarda a gaiola completa |
| UV | um conjunto, `UVMap` do MPFB, sem sobreposição na pele |
| Anel do pescoço | a cabeça manda em tudo acima de z = 1,540 (sob o queixo) a 1,560 m (nuca), com \|x\| < 0,13; o pescoço do corpo se curva até ele a partir de z 1,44. As listas de vértices são fixas: uma cabeça nova não move a emenda |
| Alargamento do pescoço | aplicado depois da emenda e **atravessa o anel**: move também vértices da cabeça no pescoço (até 7,4 mm). O peso é um único campo suave (ajuste bilaplaciano), preso em zero no queixo, nas orelhas e na linha da nuca. Nada se move no rosto, nas orelhas nem no couro cabeludo acima da linha da nuca. Pesos congelados em `body_index.npz` (`neck_w`); constantes no topo de `neck_ring.py`. `head_shape.npz` não muda |
| Regiões | grupos `region_*` em `AV_Body`: neck, shoulder, chest, back, abdomen, pelvis, upperarm, elbow, forearm, hand, thigh, knee, shin, foot (L/R) e head |
| Esqueleto | MPFB `default`, articulações dos cubos; repouso como acima |
| Pesos | até 4 ossos por vértice, nos grupos de `AV_Body` e em `body_weights.npz`. **Roupas devem copiar os pesos de `AV_Body`**, não os pesos padrão do MPFB (pelve, metacarpos e segundos ossos da canela fundidos; quadril, mãos e axilas suavizados; a coxa volta a ser dividida em `upperleg01/02` na proporção do MPFB, porque o rig de 63 ossos usa o 01 como torção) |
| Versão | `body_version` mais `hash_topology`, `hash_index`, `hash_weights`, `hash_coords`, `hash_joined`. Mudança de forma, ou subdivisão acrescentada sem mudar a ordem da gaiola, sobe a menor (reajustar roupas); mudança de ordem da gaiola, UV ou rig sobe a maior |

`hash_coords` cobre o corpo antes da emenda, fora dos vértices da cabeça: mudar só o rosto não o altera. `hash_joined` cobre as coordenadas da malha `AV_Body` como é salva (depois da subdivisão e da remoção da pele oculta, chave *Basis*, arredondadas a 0,1 mm), com cabeça e pescoço: é o que muda quando qualquer forma visível muda.

Versão 2.1.0: `hash_coords` 31dabd8a8506b83a · `hash_topology` 60a4ba90c8bf248f · `hash_index` 717bb9936d4a17b0 · `hash_weights` e74d9be6368d0e7d · `hash_joined` 8a14e8245364861e. Em relação à 2.0.0 só mudam `hash_topology` e `hash_joined`.

### Pontos de referência (id do vértice, lado esquerdo; o direito vem de `hm08.mirror`)

axilla_front 8100 · nipple 8486 · navel 4121 · hip_side 11023 · crotch 4372 · patella 11250 · heel 12453 · c7 1467 · notch 1528 · acromion 8235 · elbow_tip 10012 · ulna 10216 · outer_ankle 11444

### Medidas (mm)

| Medida | Valor | Alvo |
|---|---|---|
| Altura (sem cabelo) | 1 798,9 | 1 800 |
| Pescoço abaixo do anel (medida do contrato) | 371,3 | 370–395 |
| Pescoço de cima, mínimo em cortes inclinados z 1,55–1,58 / largura em z 1,57 | 373 / 117 | 370–380 / 115–120 |
| Largura dos deltoides, braços baixados | 534 | 535–555 |
| Peito (casco sem braços) / profundidade | 1 128 / 248 | 1 050–1 085 / 240–250 (ver limites) |
| Cintura / quadril | 814 / 1 012 | 800–820 / 980–1 015 |
| Braço / antebraço / punho | 376 / 297 / 171 | 370–385 / 292–303 / 168–174 |
| Coxa / joelho / panturrilha / tornozelo | 606 / 359 / 382 / 222 | 585–600 / 355–365 / 380–392 / 218–226 |
| Entrepernas / altura do joelho / do ombro | 884 / 502 / 1 445 | 865–880 / 500–510 / 1 440–1 450 |
| Cabeça / mão / pé | 234 / 199 / 271 | 236–242 / 192–200 / 265–272 |
| Trapézio | 22° | 20–25° |

O conjunto completo (costas C7–cintura, braço C7–punho etc.) está no `body_contract.json`. Barras de roupa (m): jean_hem 0,025 · ankle 0,091 · mid_calf 0,335 · knee 0,509 · short 0,629 · low_waist 1,014 · natural_waist 1,146.

### Triângulos

Corpo e cabeça 49 748 + rosto 5 664 = **55 412** (limite 60 mil).

## Como mudar proporções

1. Ajuste pequeno de volume: editar `BODY_TARGETS` em `body.py`. Os deslocamentos se somam por cima. Para que o ajuste ao scan acompanhe, refazer `body_shape.npz`.
2. Pescoço de cima: `TARGET`, `STIFF`, `DEPTH`, `JAW_LINE`, `NAPE_LINE`, `SIDE_TOP` em `neck_ring.py` (apagar `neck_w` de `body_index.npz` para recalcular). Ombros, trapézio, pescoço de baixo, deltoide: constantes no topo de `body_shape.py` (`TRAP_Z`, `NECK_GIRTH`, `DELTOID`); quanto do scan: `SCAN_BLEND`.
3. Depois de qualquer mudança: `--freeze`, subir `VERSION` em `body_index.py`, rodar `body_pose_test.py` e reajustar cabelo, roupas e rig.

## Testes de pose (faces invertidas por lado, malha final)

| Pose | Antes | Depois |
|---|---|---|
| Braços para cima | 0 | 1 |
| Cotovelo 90° | 14 | 0 |
| Punho fechado | 104 | 0 |
| Sentado | 22–26 | 1 |
| Passo | 0 | 1 (só do lado direito) |
| Cabeça virada, inclinada ou abaixada 30° | | 0 |

## Pendência no rig

`avatar/scripts/rig.py` hoje calcula os pesos a partir dos **padrões do MPFB**, não dos deste corpo. Enquanto ele não partir dos grupos de `AV_Body` (ou de `body_weights.npz`), as dobras voltam no rig exportado (quadril sentado e nós dos dedos). Os testes de pose acima valem para os pesos deste corpo.

## Avisos para quem roda `body.py`

- Cada execução chama `face.build_face`, que **regrava `avatar/textures/face_*`**.
- `build_face` deixa todas as *shape keys* em 1; `body.py` zera logo depois. Outro chamador precisa fazer o mesmo (`face.pose({})`).

## Limites

- **Pescoço, luz de baixo:** há uma faixa suave e fraca onde o alargamento encontra o queixo preso.
- **Entrepernas** 884 mm, 4 mm acima da faixa (o preenchimento da virilha subiu o gancho).
- Manchas suaves na luz rasante sobre os ombros somem com as sombras desligadas: são artefato de sombra, não geometria.
- **Peito:** a medida do contrato (1 128) usa outro método; o corte de laço único do auditor dá cerca de 1 070–1 090 logo abaixo da axila.
- **Pescoço:** com a cabeça abaixada 30°, a pele da nuca atravessa o cabelo preso rigidamente ao osso `head` (já acontecia na 2.0.0). O cabelo precisa usar os pesos da nuca.
- Coxa 6 mm acima do alvo, deltoides 1 mm abaixo, cabeça 2,5 mm mais curta.
- **Braços para cima** ainda pinçam o ombro e a axila; faltam os corretivos (ordem 10). Sem corretivos, o quadril sentado perde volume.
- Clavícula e outros relevos finos não cabem na malha (arestas de 19 mm): ficam para a escultura e o mapa de normais (ordem 11).
- Articulações: cotovelo, punho e joelho ficam até 6 mm do centro da seção; nas falanges médias, até 6 mm (alvo 5). A dos primeiros nós não foi medida de forma válida (o corte pega vários dedos).
- A regata e o jeans provisórios têm bordas serrilhadas no decote e nas alças. O guarda-roupa compila sobre este corpo, mas precisa de reajuste (ordem 12); fones, sapatos e `cull` também.
- As poses usam rotação direta de ossos, não controles de animação.
