# Cabelo do avatar (híbrido: casca base, mechas modeladas, cards e bake)

## Objetivo

Corte masculino com risca no meio, duas cortinas penteadas para os lados, pontas na altura dos olhos só nas
laterais, abertura de cerca de 75 mm na altura da sobrancelha, lado esquerdo um pouco mais cheio, um fio solto,
laterais e nuca em degradê, castanho escuro, seco e levemente desalinhado.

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
`sheet.png` (8 vistas), `layers.png`, `shading.png` (estúdio, luz dura lateral, contraluz), `reimport.png`.

## Camadas

```
        AV_Hair_Cards   bordas: linha da testa, risca, pontas da franja, costeletas,
        (MASK, 2 faces)         sobre as orelhas, nuca e 6 fios esvoaçantes
   ┌──────────────────────┐
   │   AV_Hair_Locks      │   24 peças: 23 mechas grandes + 1 fio solto (definem a silhueta)
   │  ┌────────────────┐  │
   │  │  AV_Hair_Base  │  │   casca lisa com o volume do corte; borda afina até a pele
   │  │    (cabeça)    │  │
```

## Triângulos

| Objeto | Triângulos | Meta | Material |
|---|---:|---|---|
| `AV_Hair_Base` | 1240 | 1000–1500 | `AVM_Hair` |
| `AV_Hair_Locks` | ~5420 | 3500–5500 | `AVM_Hair` |
| `AV_Hair_Cards` | 2120 | 1000–2500 | `AVM_HairCards` |
| **Total** | **~8780** | 6000–10000 | |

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
| `HEM` | altura `u` da borda da casca por `az` | ±0.06 do valor atual |
| `THICK` / `AZ` | espessura (mm) da casca por elevação e azimute | 1–30 |
| `FULLER_LEFT` | fator de volume do lado esquerdo | 1.00–1.12 |
| risca (`0.32` em `thickness`) | profundidade do vale da risca | 0.2–0.5; acima disso o topo vira coração |
| `LOCKS` | por mecha: nome, largura (mm), torção (graus), pontos `(az, el, lift)` | largura 14–40; lift −2 a 17 |
| `WIDTH`, `MAX_WIDTH` | escala e teto da largura das mechas | 1.0–1.3; 30–40 |
| `SWAY` | curva em S de cada mecha (mm) | −8 a 8 |
| `SEG` | segmentos ao longo da mecha | 10–18 |
| `make_base(cols, rows)` | resolução da casca; `cols` deve ser múltiplo de 5 | 30×12 a 45×18 |
| `FRINGE`, `OTHER_TIPS` | mechas que recebem cards na ponta | |
| `FLY` | caminhos dos fios esvoaçantes | 4–6; lift baixo, senão parecem arame |
| `ALPHA_CUTOFF` | corte do alfa dos cards | 0.3–0.5 |
| `ANISOTROPY` | anisotropia exportada | 0–0.6 |

### Como mudar

- **Comprimento:** mova os últimos pontos das mechas (`el` menor = mais comprido). Para nuca e costeletas, ajuste
  `HEM` e, em `make_cards`, `down` (quanto os cards passam da borda).
- **Abertura da franja:** últimos três pontos de `L1`, `L2`, `R1`, `R2`. `az` maior abre mais. Confira
  `opening_mm.brow` em `stats.json` (meta ~75) e `eye_covered_pct` (meta 0).
- **Volume:** `THICK` para o conjunto; `lift` dos pontos do meio de cada mecha para o contorno.
- **Cor:** `BASE_RGB`, `ROOT_GAIN`, `TIP_GAIN`, `TIP_WARM`, `STRAND_VAR` em `hair_bake.py`, depois `--rebake`.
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
        │ faixa da casca base (256 px)     │  opaca
v 0.125 ├───┬───┬───┬───┬───┬───┬───┬──────┤
        │ 0 │ 1 │ 2 │ 3 │ 4 │ 5 │ 6 │  7   │  cards de 256×256, com alfa
v 0.000 └───┴───┴───┴───┴───┴───┴───┴──────┘
          0–2: borda (fios paralelos, comprimentos muito variados)
          3–5: pontas de mecha (convergem)        6–7: fios esvoaçantes
```

| Arquivo | Conteúdo |
|---|---|
| `avatar/textures/hair_color.png` | RGB cor base, A alfa dos cards |
| `avatar/textures/hair_normal.png` | normal em espaço tangente |
| `avatar/textures/hair_orm.png` (1024) | R oclusão, G rugosidade (0,46–0,60) |

## Grafo de materiais

Blender (`hair_material`):

```
hair_color ── Color ──────────────────────────────► Principled.Base Color
           └─ Alpha ─ (< 0.35) ─ (1 − x) ─────────► Principled.Alpha         (só cards)
hair_orm ─── Separate Color ─ G ──────────────────► Principled.Roughness
                             └ R ─────────────────► glTF Material Output.Occlusion
hair_normal ─ Normal Map (UVMap) ─────────────────► Principled.Normal
Tangent (UV Map) ─────────────────────────────────► Principled.Tangent
Anisotropic 0.45 · Specular IOR Level 0.22 · Specular Tint quente
AVM_Hair: backface culling ligado · AVM_HairCards: duas faces, DITHERED
```

glTF exportado (conferido no JSON do GLB, registrado em `stats.json`):

| | `AVM_Hair` | `AVM_HairCards` |
|---|---|---|
| `alphaMode` / `alphaCutoff` | OPAQUE | MASK / 0.35 |
| `doubleSided` | não | sim |
| Texturas | base, metallicRoughness, normal, occlusion | idem |
| Extensões | `KHR_materials_anisotropy` (0.45), `KHR_materials_specular` | idem |

Atributos por primitiva: `POSITION`, `NORMAL`, `TANGENT`, `TEXCOORD_0`. Os cards usam normais personalizadas
tiradas da casca base, para sombrear como uma massa só.

A anisotropia é um complemento: o visual foi ajustado para funcionar sem ela. Não foi verificado se o EEVEE a
mostra, nem em um visualizador web.

## Refit em outra cabeça

1. Gere o corpo novo e rode `hair.py --body NOVO.blend --out DIR`.
2. Confira em `stats.json`: `eye_covered_pct` = 0, `opening_mm.brow` ≈ 75, `degenerate_faces` = 0.
3. Olhe `sheet.png`.

O script usa de `AV_Body`, `AV_Eye_L` e `AV_Brows` o raio do couro cabeludo (por raios), a altura dos olhos, o
topo do crânio, a meia-largura da cabeça e as sobrancelhas. Testado nas cabeças `variants/C` e `variants/before`
sem editar parâmetros.

## Plano de LOD (ainda não implementado)

| Nível | Conteúdo | Triângulos aproximados |
|---|---|---:|
| LOD0 | atual | 8900 |
| LOD1 | `SEG=10`, sem a camada superior dos cards e sem fios esvoaçantes | 5000 |
| LOD2 | casca base + mechas fundidas (`SEG=6`, sem faces de baixo), sem cards, atlas 512 | 2000 |

## Limites conhecidos

- A pele aparece através do cabelo muito curto da nuca e das laterais; um degradê pintado na pele resolveria
  (módulo do corpo).
- A linha da testa no centro, sob a risca, ainda é um pouco reta e chapada.
- De cima, algumas mechas ainda se cruzam em X.
- Sobre a orelha esquerda, na vista 3/4, resta um trecho áspero e claro onde mechas e cards se encontram.
- As cortinas caem mais do que se abrem em onda, comparadas às referências de barbearia.
- O tom é mais claro e quente que o da folha 7, e os fios esvoaçantes ainda parecem um pouco arame.
- Em contraluz o cabelo fica quase preto; o brilho de borda depende da luz do visualizador.
- As mechas não têm ossos nem física.
- `AV_Hair` deixou de existir: quem anexava esse objeto deve anexar `AV_Hair_Base`, `AV_Hair_Locks` e
  `AV_Hair_Cards`.
- `hair.blend` referencia `avatar/textures` por caminho relativo; mova os dois juntos.

## Solução de problemas

| Sintoma | Causa provável | Correção |
|---|---|---|
| Olho coberto | ponta de `L1/L2/R1/R2` baixa ou perto do centro | aumentar `az` dos últimos pontos |
| Retângulos escuros nos cards | alfa sem esmaecer a raiz | manter `fade` em `hair_bake.py`, `--rebake` |
| Dentes de pente na nuca | cards de borda convergindo | tiles 0–2 com `gather` baixo e comprimento variado |
| Faixa escura na borda | cards mais escuros que a base | faixa `along` dos cards (0.80–1.00) |
| Topo em formato de coração | risca funda ou lift alto em `L4/R4` | reduzir |
| Fios parecem arame | `FLY` com lift alto | reduzir |
| Materiais sem textura no GLB | nós de cor adicionados no material | levar o efeito para o bake |
