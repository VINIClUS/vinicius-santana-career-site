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

Para mudar só a forma (sem FaceBuilder, fotos ou scipy):

```sh
python3 avatar/scripts/head_shape.py --refine
```

`refine()` parte sempre do ajuste guardado no npz (`fit`, `offset_fit`, `fit_*`), então pode ser repetido sem acumular.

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
| Sobrancelha (altura, espessura, comprimento) | `brow_shape()`, `BROW_IN`, `BROW_OUT`; fios em `brow_texture()` |
| Cílios | `LID_LASH`, `make_lashes()` |
| Pele, zonas, barba feita, lábios, pinta | `paint_skin()`, `SKIN_BASE`, `SKIN_ROUGH` |
| Sombra de cabelo curto | `avatar/work/hair/scalp_mask.npz` (chave `density`, 0 a 1 por vértice base), `SCALP_STRENGTH` |
| Dentes | `TOOTH_W`, `ARCH_*`, `CROWN`, `teeth_arches()`, `teeth_texture()` |
| Forma (olhos, pálpebras, lábios, narinas, bochechas, queixo, orelhas) | `refine()` em `head_shape.py` |
| Luz e brilho no olho | `studio.py`: `SPECULAR` e `CATCH` |

A luz de preenchimento não gera especular e a principal gera 12%. O brilho do olho vem de `ST_catch`, uma lâmpada só de
especular. Fora deste estúdio (web, outra cena), o brilho depende das luzes da cena.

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

Misturas prontas em `face.EXPRESSIONS`: `neutral`, `smile`, `grin`, `wink`, `surprise`, `blink`, `jaw`, `viseme`.

Corretivas já dentro das chaves: lábio inferior em U na boca aberta, `viseme_O` arredondado, maçã do rosto e covinha no
sorriso, arco do lábio que se abre no `mouthUpperUp`, pálpebras que contornam o globo.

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
- Piscar junto com sorriso faz os cílios inferiores aparecerem por cima da pálpebra fechada.
- Há um traço fino no alto da asa do nariz em alguns ângulos.
- Sem mapa normal: poros e linhas finas ficam para o *bake* do modelo de 1M.
- *Drivers* não saem no GLB: a web precisa calcular as duas chaves `_mid`.
- O ajuste completo (`head_shape.py` sem `--refine`) não foi rodado depois da mudança.
- O pescoço é do módulo do corpo; o refinamento da cabeça não mexe abaixo dele.
