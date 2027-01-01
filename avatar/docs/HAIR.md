# Cabelo do avatar (híbrido: casca base, mechas modeladas, cards e bake)

## Objetivo

Corte masculino com risca quase no meio (8 mm para a direita do personagem) e franja **assimétrica**: a massa varre para a
**esquerda** dele (lado da pinta) e desce até a sobrancelha e o canto do olho em mechas sobrepostas de comprimentos
diferentes; a direita é mais leve e curta, com a testa aparecendo na têmpora. Três fios soltos curvos (`S1 S1b S1c`), sem
fileira de dentes iguais na linha da testa, costeletas em fios afilados sem borda reta, laterais e nuca em degradê,
castanho escuro (L* mediano 15–18 no render montado, luz de estúdio atual) com brilho largo e suave.

O orçamento é gasto na **silhueta**, não no interior do volume.

Referências (somente links; nenhuma imagem de pessoa entra no repositório):

- <https://taperloom.com/curtain-bangs-for-men/>
- <https://menhaircuts.net/haircuts/curtains-haircut-middle-part/>
- <https://www.readysleek.com/taper-fringe-middle-part/>

## Como reconstruir

```bash
avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
```

| Opção | Efeito |
|---|---|
| `--out DIR` | destino (padrão `avatar/work/hair`) |
| `--textures DIR` | atlas (padrão `avatar/textures`); é gerado se não existir |
| `--rebake` | gera o atlas de novo |
| `--no-render` | não gera as folhas de imagem (mais rápido, para testar refit) |
| `--tag NOME --views a,b` | só renderiza uma iteração em `OUT/renders/NOME`, sem salvar nada |
| `--stage base\|locks\|cards\|full` | para nas etapas intermediárias |
| `--mode shaded\|silhouette\|clay\|layers` | modo de visualização |

Só o atlas: `avatar/scripts/blender.sh --python avatar/scripts/hair_bake.py`.

O arquivo do corpo é apenas lido. Saídas: `hair.blend` (os três objetos, texturas por caminho relativo),
`hair.glb`, `hair_guides.json` (linhas centrais e larguras das mechas, para a escultura de 1M), `stats.json`,
`sheet.png` (8 vistas; a regata só aparece na vista de topo, onde a pele coberta não existe), `layers.png`, `shading.png` (estúdio, luz dura lateral, contraluz), `reimport.png`.

## Camadas

```
AV_Hair_Cards   degradê das laterais e nuca, costeletas, linha da testa e risca, pontas das mechas, 18 fios soltos
AV_Hair_Locks   mechas modeladas: franja (frente), três níveis atrás, camada lateral, redemoinho, peças soltas
AV_Hair_Base    casca: volume do topo e a espessura do degradê, a partir da borda (HEM)
```

## Mapa do corte por zona

Alturas em mm na cabeça de desenho; nas outras cabeças elas são deslocadas pelos marcos (ver *Refit*).

| Zona | Como é construída | Pontas / borda |
|---|---|---|
| Franja | `L1–L4` e `R1` varrem para a esquerda; `R2–R4` voltam para trás à direita; subpontas `FL2 FL3 FR2 FR3`; fios `S1 S1b S1c`; à direita, franja leve `R5–R8` varrida para fora, com fios curtos sobre o degrau da têmpora | sobrancelha e canto do olho à esquerda; perto do fim da sobrancelha à direita |
| Topo e crista lateral | `U` (7 por lado) sobre `M` (6 por lado) | `U` z1728–1760, `M` z1736–1754 |
| Coroa única | `P0–P4`, da risca até o redemoinho, cobrindo o polo da casca | — |
| Têmpora | `T` (3 por lado) sob o fim da franja | z1688–1709 |
| Redemoinho | `K0–K9`, uma espiral horária, centro 10 mm à direita (`WHORL`) | emplumadas |
| Atrás | `B1`, `B2`, `B3`, mais 13 nas frestas de `B1`/`B2` (`B?g`) com duas subpontas (`B?s`) em uma a cada duas | z≈1690–1745 |
| Contorno | `X0–X5`, mechas finas levantadas; `X5` deitada | — |
| Costeleta | casca encurtada no pé + fios afilados de comprimentos diferentes; fios finos cruzam os dois cortes | ponta irregular, sem borda reta |
| Sobre a orelha | arco arredondado da casca + cards | cards 7–9 mm acima do topo da orelha |
| Atrás da orelha e nuca | queda curta, U; os últimos cards cruzam o centro | nuca arredondada, cards até z≈1599 |

Alturas medidas na cabeça final (`body.blend` 2.1.0, hash `31dabd8a8506b83a`).

- **Raiz da franja na risca:** a borda da casca fica recuada ~1,8 mm (irregular) sob os cards, e duas fileiras de fios
  finos quebram a linha; sem isso o fim do alfa da casca aparece como uma fileira de dentes quadrados.
- **Mechas vizinhas `B2e0`/`B2e1`:** cobrem as laterais de pontas que ficavam expostas por mais de 25 mm.

## Tabela do degradê

Espessura total (mm) sobre a pele, por altura acima da borda (`TAPER_SIDE`, `TAPER_BACK`):

| Altura acima da borda | 0 | 10 | 20 | 32 | 46 | 56 | 71 | 91 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Lateral | 0,7 | 3 | 5 | 8 | 11 | 14 | — | — |
| Nuca (centro) | 0,5 | 1 | 1,5 | 2 | 2,75 | 3,5 | 5 | 9 |

Na lateral a casca é até 4 mm mais fina acima de 30 mm, porque as mechas somam a sua profundidade. A transição
para a espessura do topo (`THICK`) vem depois do último valor. Tesoura baixa, sem máquina zero.

Os cards do degradê formam sete fileiras (`CARD_ROWS`: ponta acima da borda, comprimento, afastamento), com meia
peça de deslocamento entre fileiras e direção para baixo e para trás. **Borda macia:** nas duas primeiras fileiras
os cards têm 4–5 mm (8 nas outras), passo de 2,6° ±30 % e comprimentos desiguais; os tiles 0 e 1 do atlas são ralos
(38 e 70 fios). O alfa é um corte duro, então é a geometria que faz a borda.

## Triângulos

| Objeto | Triângulos | Material |
|---|---:|---|
| `AV_Hair_Base` | 2800 (80 colunas × 18 fileiras) | `AVM_HairCards` |
| `AV_Hair_Locks` | ~16200 | `AVM_Hair` |
| `AV_Hair_Cards` | ~5820 | `AVM_HairCards` |
| **Total** | **~24850** (teto 25000) | |

Os valores exatos de cada build estão em `stats.json`.

## Sistema de coordenadas

Tudo é escrito em coordenadas relativas à cabeça:

- `az`: graus em torno do centro da cabeça; 0 = frente, +90 = esquerda do personagem, ±180 = nuca;
- `el`: elevação em graus a partir do centro (90 = topo);
- `u`: altura normalizada; 0 = centro dos olhos, 1 = topo do crânio;
- `lift` e espessuras: milímetros em uma cabeça de referência, escalados pela largura da cabeça (`Head.k`).

## Parâmetros (`hair.py`)

| Nome | Significado | Faixa segura |
|---|---|---|
| `HEM` | altura `u` da borda da casca por `az` (cabeça de desenho) | ±0.04 |
| `COLS` | colunas da casca, juntas na costeleta e atrás da orelha | manter 80 |
| `THICK` / `AZ` | espessura (mm) do topo e da frente por elevação e azimute | 1–30 |
| `TAPER_SIDE`, `TAPER_BACK` | tabela do degradê | ±1,5 mm |
| `layered()` | mechas por nível: raiz, ponta (`az`, altura), largura, `lift` | |
| `CARD_ROWS`, `over` | fileiras do degradê e quanto passam da borda | `over` 2–7 mm |
| `EAR_OUT`, `EAR_STEP` | detecção da orelha | 2–5 mm |
| `REF_Z`, `REF_AZ` | marcos medidos na cabeça de desenho | não mudar |
| `FULLER_LEFT` | fator de volume do lado esquerdo | 1.00–1.12 |
| risca (`0.32` em `thickness`) | profundidade do vale da risca | 0.2–0.5; acima disso o topo vira coração |
| `LOCKS` | por mecha: nome, largura (mm), torção (graus), pontos `(az, el, lift)` | largura 14–40; lift −2 a 17 |
| `WIDTH`, `MAX_WIDTH` | escala e teto da largura das mechas | 1.0–1.3; 30–40 |
| `SWAY` | curva em S de cada mecha (mm) | −8 a 8 |
| `SEG` | segmentos ao longo da mecha | 10–18 |
| `make_base(rows)` | fileiras da casca | 16–20 |
| `FRINGE` e nomes `B M U K` | mechas que recebem cards na ponta | |
| `SCALP_*` | densidade e largura da máscara do couro cabeludo | |
| `FLY` | fios soltos (raiz, ponta, `lift`) | 14–20; lift até 3, senão parecem arame |
| `FADE` | graus de esmaecimento acima da borda da casca, por `az` | 5–30 (curto na testa, senão surge uma mancha clara na risca) |
| `FADE_U` | U do atlas onde o esmaecimento começa; igual a `BASE_FADE` no bake | 0.7–0.85 |
| `BLUNT` | quanto a ponta de cada mecha afina (padrão 0.88; menor = ponta menos fina) | 0.55–0.9 |
| `SHEEN_MIX` | quanto as normais das mechas puxam para a direção radial (brilho uniforme) | 0.3–0.6 |
| `ALPHA_CUTOFF` | corte do alfa dos cards | 0.3–0.5 |
| `ANISOTROPY` | anisotropia exportada; manter 0 (ver *Grafo de materiais*) | 0 |

### Como mudar

- **Comprimento:** na frente, os últimos pontos das mechas; nos lados e atrás, a altura da ponta em `layered()`;
  nuca e costeletas, `HEM` e `over`.
- **Franja:** pontos finais de `L1–L3`/`R1` (esquerda dele, `az` positivo) e `R2–R4`; `PART_X` move a risca. Confira
  `eye_covered_pct` (meta 0). Não insira mechas antes das de `layered()`: a posição na lista escolhe a faixa do atlas.
- **Volume:** `THICK` para o conjunto; `lift` dos pontos do meio de cada mecha para o contorno.
- **Cor:** `BASE_RGB` (2C221B), `ROOT_GAIN`, `TIP_GAIN`, `TIP_WARM`, `STRAND_VAR` em `hair_bake.py`, depois `--rebake`.
- **Transição para a pele:** `SKIN_FADE` (cor), `BASE_FADE` e `BASE_BREAK` (onde a faixa da base clareia e onde se
  desfaz em fios). Se o tom da pele mudar, ajuste `SKIN_FADE`.
  Não altere a cor nos materiais: o glTF não leva nós de mistura.

## Bake (`hair_bake.py`)

1. Fios temporários (meios-tubos, semente fixa) são gerados já deitados no layout do atlas, da raiz à ponta em U.
2. Duas fotos ortográficas em EEVEE: normal e dados (altura, variação por fio, posição raiz-ponta).
3. Em numpy: AO derivado da altura, cor (degradê, variação e AO multiplicados), dilatação sob o alfa, normal
   atenuada, ORM em meia resolução.
4. PNGs próprios com filtro por linha. Total atual ≈ 1,3 MB (limite 4 MB).

Como o plano é chato, a normal do mundo já é a normal em espaço tangente (+Y); não há cage nem Cycles.

Layout do atlas 2048×2048 (v a partir de baixo):

```
v 1.000 ┌──────────────────────────────────┐
        │ 6 faixas de mecha (256 px cada)  │  opacas
v 0.250 ├──────────────────────────────────┤
        │ faixa da casca base (256 px)     │  alfa só no fim (U > 0.87)
v 0.125 ├───┬───┬───┬───┬───┬───┬───┬──────┤
        │ 0 │ 1 │ 2 │ 3 │ 4 │ 5 │ 6 │  7   │  cards de 256×256, com alfa
v 0.000 └───┴───┴───┴───┴───┴───┴───┴──────┘
          0: restolho (único com pele entre os fios)   1: curto   2: médio
          3–5: pontas de mecha      6: fios soltos      7: linha da testa
```

| Arquivo | Conteúdo |
|---|---|
| `avatar/textures/hair_color.png` | RGB cor base, A alfa dos cards e da borda da casca |
| `avatar/textures/hair_normal.png` | normal em espaço tangente |
| `avatar/textures/hair_orm.png` (1024) | R oclusão, G rugosidade (0,58–0,70) |

## Grafo de materiais

Cor: o alvo é a cor renderizada da frente iluminada no estúdio (cerca de `#2E211A`), não a cor base
(`BASE_RGB` em `hair_bake.py`). Acima de 0.15 o especular deixa o three.js marrom acinzentado.

Blender (`hair_material`):

```
hair_color ── Color ──────────────────────────────► Principled.Base Color
           └─ Alpha ─ (< 0.35) ─ (1 − x) ─────────► Principled.Alpha         (só cards)
hair_orm ─── Separate Color ─ G ──────────────────► Principled.Roughness
                             └ R ─────────────────► glTF Material Output.Occlusion
hair_normal ─ Normal Map (UVMap) ─────────────────► Principled.Normal
Tangent (UV Map) ─────────────────────────────────► Principled.Tangent
Anisotropic 0 · Specular IOR Level 0.15 · Specular Tint levemente quente
AVM_Hair (mechas): backface culling ligado · AVM_HairCards (cards e casca base): duas faces, DITHERED
```

glTF exportado (conferido no JSON do GLB, registrado em `stats.json`):

| | `AVM_Hair` | `AVM_HairCards` |
|---|---|---|
| `alphaMode` / `alphaCutoff` | OPAQUE | MASK / 0.35 |
| `doubleSided` | não | sim |
| Texturas | base, metallicRoughness, normal, occlusion | idem |
| Extensões | `KHR_materials_specular` | idem |

Atributos por primitiva: `POSITION`, `NORMAL`, `TANGENT`, `TEXCOORD_0`. Cards e casca base usam normais
personalizadas (superfície + direção radial, sem apontar para baixo), para sombrear como uma massa só; as mechas
usam normais parcialmente radiais (`SHEEN_MIX`).

As imagens do atlas são lidas como `CHANNEL_PACKED` (alfa reto); pré-multiplicadas, as bordas dos cards ficam
pretas. Em câmera ortográfica, use `clip_start`/`clip_end` justos (ex.: 0,8 e 2,0): com 0,1–1000 o EEVEE perde
precisão e desenha traços pretos entre cards sobrepostos.

Sem anisotropia: no GLB montado (sem tangentes) o three.js pintava traços pretos no verso dos cards e um brilho
branco no redemoinho. No EEVEE o render é idêntico, pixel a pixel, com 0.45 ou 0. Medido com three 0.183 em
Chromium sem GPU.

## Refit em outra cabeça

1. Rode `hair.py --body NOVO.blend --out DIR`.
2. Confira em `stats.json`: `eye_covered_pct` = 0, `opening_mm.brow` ≈ 60–74, `degenerate_faces` = 0.
3. Olhe `sheet.png`, principalmente a costeleta contra a orelha.

Não há índices de vértice: as orelhas são achadas pela forma (o que se destaca da lateral da cabeça) e, com o
topo do crânio, dão o pé e o topo da orelha e o azimute da frente e de trás dela. `HEM`, colunas, pontas das
mechas e cards, escritos na cabeça de desenho, são deslocados por esses marcos (`Head.wz`, `Head.wa`). A franja
segue as coordenadas relativas antigas. Testado na cabeça de desenho e na cabeça natural nova, que tem outra
contagem de vértices.

## Esqueleto (pendente em `rig.py`)

O cabelo não pode seguir só o osso `head`: a pele sob a nuca tem peso de cabeça mediano de 0,36. Só com `head`, a
borda da nuca entra até 18 mm na pele (olhar para cima) ou descola até 11 mm (virar 40°). `AV_Hair_Cards` e
`AV_Hair_Base` com z < 1,68 m e y > −0,02 (atrás) precisam dos pesos do vértice de pele mais próximo.
`AV_Hair_Locks` segue só `head`. Simulado no `AV_Rig` em sete poses: nada entra mais de 1 mm e nada descola mais
de 3 mm.

Desde o corpo 2.1.0, raios muito inclinados a partir do centro da cabeça podem sair pelo pescoço sem tocar a pele;
`Head.el_at` trata isso como "abaixo".

## Plano de LOD (ainda não implementado)

| Nível | Conteúdo | Triângulos aproximados |
|---|---|---:|
| LOD0 | atual | 19000 |
| LOD1 | `SEG` menor, sem níveis `T`/`X` e sem fios soltos | 10000 |
| LOD2 | casca + mechas fundidas, sem cards, atlas 512 | 4000 |

## Sombra de cabelo curto na pele (`scalp_mask.npz`)

Todo build completo grava `avatar/work/hair/scalp_mask.npz`, chave `density`: 19158 valores de 0 a 1, um por
vértice base MPFB (ordem de `body_maps.npz` `styled_full`). `face.py` já lê o arquivo e escurece a pele em
`0.55 * density ** 1.25` na próxima geração da cabeça.

- na borda: 0,70 nas laterais e nuca (cerca de 35 % da tinta) e 0,45 na testa (cerca de 20 %);
- para fora: zero em 13,5 mm (5 mm na testa); para dentro: 1 a partir de 6 mm;
- orelhas (`head_shape.npz` `ears`), ajudantes MPFB e superfícies internas ficam em 0;
- a distância é medida até a linha da borda no couro cabeludo, não só em altura;
- a malha base tem espaçamento de cerca de 5–10 mm, então o degradê de 13,5 mm tem poucos passos.

Depois de mudar o corte ou a cabeça: rode `hair.py` e depois gere a cabeça de novo.

## Visualizador web

`node avatar/work/hair/viewer/shot.mjs /avatar/work/hair/hair.glb` (depois de `viewer/head.py`) carrega o GLB em
three.js no Chromium sem janela e salva cortes em `viewer/` (risca, costeleta, orelhas, nuca, têmpora, costas); `viewer/cause.mjs` compara a nuca como está, sem AO,
sem a casca e sem luz. Os traços pretos do EEVEE (recorte da câmera) não aparecem ali. Apareciam outras marcas
quase pretas entre os cards e sulcos na casca: era a oclusão da faixa da casca aplicada duas vezes (na cor e no
ORM). A faixa agora tem a oclusão comprimida em torno da média (`hair_bake.py`); restam pontos escuros pequenos.
`viewer/` e `scalp_mask.npz` estão fora do git.

## Limites conhecidos

- A pele quase não aparece entre os fios; o degradê visual na pele depende da máscara ser pintada.
- Atrás, parte da casca ainda aparece entre as mechas (13 % entre z1690 e 1760).
- Os fios soltos aparecem pouco a 400 px; em contraluz o cabelo fica quase preto.
- O contorno de trás fica aquém das profundidades do cabeleireiro da primeira rodada; a coroa foi baixada de propósito.
- `audit/hemtest.py` edita o código antigo por texto; não roda contra o `hair.py` atual.
- As mechas não têm ossos nem física.
- O ray tracing de tela do EEVEE pinta de preto o verso dos cards com dithering ao lado da cabeça. Só no
  `hair.blend`, `AV_Hair_Cards` usa a cópia `AVM_HairStrands` (`BLENDED`); o `hair.glb` continua com alfa mask.
- `hair.blend` referencia `avatar/textures` por caminho relativo; mova os dois juntos.

## Solução de problemas

| Sintoma | Causa provável | Correção |
|---|---|---|
| Olho coberto | ponta de `L1/L2/R1/R2` baixa ou perto do centro | aumentar `az` dos últimos pontos |
| Traços pretos entre cards | recorte largo da câmera ou textura pré-multiplicada | ver *Grafo de materiais* |
| Retângulos escuros nos cards | alfa sem esmaecer a raiz | manter `fade` em `hair_bake.py`, `--rebake` |
| Costeleta sobre a orelha | marco da frente da orelha errado | conferir `Head.az_knots`, `EAR_STEP` |
| Faixa escura na borda | cards mais escuros que a base | faixa `along` dos cards (0.80–1.00) |
| Topo em formato de coração | risca funda ou lift alto em `L4/R4` | reduzir |
| Fios parecem arame | `FLY` com lift alto | reduzir |
| Contorno claro nas bordas das mechas | especular alto ou `SHEEN_MIX` baixo | reduzir especular, aumentar `SHEEN_MIX` |
| Faixa dura na testa ou nuca | `FADE` curto | aumentar `FADE` no `az` correspondente |
| Materiais sem textura no GLB | nós de cor adicionados no material | levar o efeito para o bake |
