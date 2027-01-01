# Rosto do avatar

Rosto de um homem jovem (21 a 24 anos), *stylized realism*. Código em `avatar/scripts/face.py`; forma da cabeça em
`avatar/scripts/head_shape.py` e `avatar/data/head_shape.npz`.

## Como reconstruir

O rosto é construído dentro do build do corpo:

```python
import face
info = face.build_face(body_obj, dict(base_full=base, styled_full=final))
```

`body_obj` pode ter qualquer subdivisão e qualquer corte de faces: tudo é definido nos vértices base do MPFB.
Se o corpo já tiver UVs (layout do MPFB), elas são mantidas.

Para mudar só a forma (sem FaceBuilder, fotos ou scipy, mas com o arquivo local do ajuste):

```sh
python3 avatar/scripts/head_shape.py --refine
```

`--refine` precisa de `avatar/work/head/head_shape_fit.npz`, um arquivo local (fora do git) criado pelo ajuste completo
(`head_shape.py` sem `--refine`). O `head_shape.npz` versionado não tem os campos do ajuste (`fit`, `offset_fit`, `fit_*`).
`refine()` parte sempre do ajuste guardado nesse arquivo, então pode ser repetido sem acumular.

## Partes e materiais

| Parte | Objeto | Material | Textura | Triângulos |
|---|---|---|---|---|
| Pele, lábios, pinta, sardas | `AV_Body` | `AVM_Skin` | `face_color.png`, `face_orm.png` (G = rugosidade), 2048 e 1024 px | do corpo |
| Olhos (esfera com córnea saliente) | `AV_Eye_L`, `AV_Eye_R` | `AVM_EyeWhite`, `AVM_Iris` | `face_eye.png` | 1.296 cada |
| Sobrancelhas (faixa colada à pele) | `AV_Brows` | `AVM_Brow` | `face_brow.png`, fios desenhados por código | 500 |
| Cílios | `AV_Lashes` | `AVM_Lash` | `face_lash.png` | 368 |
| Dentes e gengiva (dois arcos próprios) | `AV_Teeth` | `AVM_Teeth` | `face_teeth.png`, desenhada por código | 1.756 |
| Língua | `AV_Tongue` | `AVM_Tongue` | cor lisa | 448 |

Texturas: cerca de 2 MB no total. Nenhuma usa pixels de foto.

## Onde mudar o visual (`face.py`)

| Quero mudar | Onde |
|---|---|
| Cor da íris, pupila, esclera | `eye_texture()`, `IRIS_R`, `PUPIL_R` |
| Direção do olhar em repouso | `make_eye()` (`yaw`, `pitch`); `face.gaze(yaw, pitch)` em graus |
| Sobrancelha (altura, espessura, comprimento) | `brow_ink()` (espessura pintada), `brow_shape()` (onde a faixa fica, gravado no `body.blend`), `BROW_IN`, `BROW_OUT` |
| Cílios | `LID_LASH`, `make_lashes()` |
| Laranja e sombra da parte de baixo do rosto | `ORANGE_CUT`, `SHADE`, fim de `paint_skin()` |
| Pele, zonas, barba feita, lábios, pinta | `paint_skin()`, `SKIN_BASE`, `SKIN_ROUGH` |
| Sombra de cabelo curto | `avatar/work/hair/scalp_mask.npz` (chave `density`, 0 a 1 por vértice base), `SCALP_STRENGTH` |
| Dentes | `TEETH_EDGE` (bordo dos de cima, uma linha nivelada), `TOOTH_W`, `ARCH_*`, `CROWN`, `teeth_arches()`, `teeth_texture()` |
| Desenho da boca aberta | `shape_deltas()`: curvas `edge_curve()` de `mouthUpperUp`/`mouthLowerDown` e oval de `viseme_O` |
| Risco na asa do nariz | `soften_wing()` (só normais de sombreamento) |
| Forma (olhos, pálpebras, lábios, narinas, bochechas, queixo, orelhas) | `refine()` em `head_shape.py` |
| Luz e brilho no olho | `studio.py`: `SPECULAR`, `EYE_KEY` e `CATCH` |

A luz principal `ST_key` mantém especular 1,0 para pele, cabelo, roupa e fones. Só os olhos mudam, por *light
linking* (verificado no EEVEE 5.3 por render): os objetos `AV_Eye*` ficam fora da `ST_key` e recebem a cópia
`ST_key_eye` (especular 0, energia e cor seguem a principal por *driver*) mais `ST_catch`, o único brilho do olho.
`aim()` funciona em cenas sem olhos. `ST_fill` continua sem especular. Com a principal a 1,0 a pele não ficou
brilhante, então a rugosidade não mudou. Fora deste estúdio (web, outra cena), o brilho depende das luzes da cena.

A linha dos dentes de cima é reta e simétrica. Em `grin` e `wink` o lábio de cima faz um arco acima dela e o de baixo
passa por baixo; em `neutral`, `smile` e `surprise` os lábios cobrem os dentes.

## Expressões

*Shape keys* com os mesmos nomes em `AV_Body`, `AV_Brows`, `AV_Lashes`, `AV_Teeth` e `AV_Tongue` (cada objeto tem só as
que o movem). `face.pose(pesos)` ajusta todas de uma vez.

- Sobrancelha: `browDownLeft/Right`, `browInnerUp`, `browOuterUpLeft/Right`.
- Olho: `eyeBlink`, `eyeSquint`, `eyeWide`, `eyeLookUp/Down/In/Out` (`Left/Right`). As `eyeLook*` movem só as pálpebras;
  o globo gira à parte (ossos ou `face.gaze`).
- Bochecha e nariz: `cheekPuff`, `cheekSquintLeft/Right`, `noseSneerLeft/Right`.
- Mandíbula: `jawOpen`, `jawForward`, `jawLeft`, `jawRight`.
- Boca: `mouthClose`, `Funnel`, `Pucker`, `Left`, `Right`, `RollLower/Upper`, `ShrugLower/Upper`, e em pares
  `Smile`, `Frown`, `Dimple`, `LowerDown`, `UpperUp`, `Press`, `Stretch`; `tongueOut` (só na língua).
- Visemas: `viseme_aa, CH, DD, E, FF, I, O, PP, RR, SS, TH, U, kk, nn`.
- `eyeBlinkLeft_mid`, `eyeBlinkRight_mid`: corretivas de meio caminho, comandadas por *driver* (`4·v·(1−v)`).
- `eyeBlinkLeft_smile`, `eyeBlinkRight_smile` (corpo e cílios): fecham a pálpebra numa linha só quando piscar e sorrir
  se somam. *Driver*: `eyeBlink · min(cheekSquint / w, 1)`, com `w` = 0,75 (esquerda) e 0,65 (direita), do mesmo lado.

### Rosto em repouso: `calm`

`face.EXPRESSIONS["calm"]` ("calmo, presente") é a base do build e de todos os clipes. `neutral` continua sendo a
forma congelada, sem chave nenhuma.

| Chave | Valor |
|---|---|
| `eyeBlinkRight` | 0,015 |
| `browDownLeft`, `browDownRight` | 0,05 e 0,04 |
| `browInnerUp` | 0,08 |
| `mouthSmileLeft`, `mouthSmileRight` | 0,12 e 0,095 (cerca de 1,3 e 1,1 mm) |
| `mouthDimpleLeft` | 0,03 |

As trilhas faciais dos clipes em `avatar/motion/*/manifest.json` foram gravadas sobre o repouso anterior e precisam ser
geradas de novo.

Os `eyeBlink*_mid` seguem sozinhos por *driver* (na web, pela fórmula). Para somar uma expressão por cima use
`face.over(expr)`: `valor = base + (1 − base) · expressão`; `eyeWide` devolve as pálpebras e `browInnerUp` devolve a
testa franzida. `face.pose()` zera o que não recebe, então passar só a expressão apaga o repouso.

`build.py` aplica `calm` depois do `rig.py`. O `body.blend` é salvo com o rosto neutro e não mudou.

As texturas saem sem rodar `body.py`: `avatar/scripts/blender.sh --python avatar/scripts/face.py [-- PASTA]` lê o
`body.blend` publicado sem salvá-lo.

Misturas prontas em `face.EXPRESSIONS`: `calm`, `neutral`, `smile`, `grin`, `wink`, `surprise`, `blink`, `jaw`, `viseme`.

Corretivas já dentro das chaves: lábio inferior em U na boca aberta, `viseme_O` arredondado, maçã do rosto e covinha no
sorriso, arco do lábio que se abre no `mouthUpperUp`, pálpebras que contornam o globo.

`face_color.png` e `face_orm.png` saem do build do corpo e mudam um pouco (ruído do couro cabeludo e bordas das ilhas
de UV) quando o corpo muda. Gere-os de novo no último build antes de commitar.

### Mapas assados do corpo

`paint_skin()` mistura `body_tint.png` na cor e põe `body_ao.png` no canal R do `face_orm.png`. `face.skin_maps()`
liga `body_normal.png` no `AVM_Skin` e a oclusão no grupo `glTF Material Output` (só o glTF usa; o EEVEE ignora). O
`build.py` chama `skin_maps()` porque o material do `body.blend` publicado é anterior aos mapas. Se o `master.py`
rodar de novo, repinte as texturas do rosto.

Na linha entre os lábios, `paint_skin()` levanta a oclusão do R até 0,87 numa faixa suave (`LIP_AO_FLOOR`,
`LIP_AO_SOFT`): no three.js ela escurecia a linha de L 42 para 23; agora fica em 37 (com só o ambiente, de 51 para 46).
GLB exportado antes disso precisa ser exportado de novo.

## Licenças e origem

| Origem | Uso | Licença |
|---|---|---|
| MakeHuman system assets: `eyelashes01`, `eyelashes02`, `tongue01`, `teeth_base` (este só como régua para posicionar a língua) | cílios, língua | CC0 no cabeçalho dos `.mhclo`, `.obj` e `.mhmat` usados; nenhuma menção a AGPL nesses arquivos; os PNG vêm no mesmo pacote |
| MPFB `base.obj` e *targets* `faceunits01`, `visemes02` | UVs e expressões | CC0 |
| Olhos, sobrancelhas, dentes, pele, lábios | gerados por código | do projeto |

Baixados e **não** usados: as sobrancelhas e os cílios da Mindfront (`eyebrows01`, `eyelashes01`, CC0; milhares de faces
cada); as sobrancelhas do sistema, avaliadas só pela textura (várias finas ou arqueadas; não foram testadas na cabeça);
e os dentes `teeth_base`, `shape01` e `shape03`, testados na cabeça e lidos como cacos no sorriso aberto. O `face.py`
baixa o pacote do sistema (`files.makehumancommunity.org`, cerca de 280 MB) para `avatar/work/face/dl` se ele não
estiver lá.

## Limites conhecidos

- Com a boca toda aberta, os dentes de baixo não aparecem, e o lábio inferior ainda faz uma leve ponta no centro.
- Na contraluz a orelha não acende (o brilho vermelho pedido na auditoria não apareceu).
- A asa do nariz tem uma dobra mínima na malha em repouso (congelada); o risco é escondido só pelas normais. A dobra
  em si fica para a escultura de 1M.
- Piscando, a ponta externa dos cílios sobe um pouco.
- Sem mapa normal: poros e linhas finas ficam para o *bake* do modelo de 1M.
- *Drivers* não saem no GLB: a web precisa calcular as chaves `_mid` e `_smile` com as fórmulas acima.
- O ajuste completo (`head_shape.py` sem `--refine`) não foi rodado depois da mudança.
- O pescoço é do módulo do corpo; o refinamento da cabeça não mexe abaixo dele.
