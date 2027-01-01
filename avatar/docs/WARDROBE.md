# Guarda-roupa do avatar

Cada peça é independente: tem pasta, amarração ao corpo, máscara de pele, correções de pose, licença e manifesto.

```
avatar/scripts/wardrobe.py          comum: marcos do corpo, malha, bake, amarração, pesos, poses, testes, licenças
avatar/scripts/clothes.py           veste um conjunto e renderiza
avatar/wardrobe/outfits/<id>.json   conjuntos
avatar/wardrobe/<id>/
    garment.py ou source.md         gerador (peça própria) ou origem
    <id>.blend  <id>.mhclo          objeto (com shape keys e pesos) e amarração MakeClothes
    hidden.npz                      pele que só esta peça esconde
    textures/   manifest.json
    source/                         só peça de terceiros: cópia sem alteração da malha e do .mhclo
```

## Comandos

Todos começam com `avatar/scripts/blender.sh --python avatar/scripts/clothes.py --`.

| Argumentos | Efeito |
|---|---|
| `--body avatar/work/body/body.blend` | gera, assa, amarra, pesa, dá as chaves `cor_*` e salva |
| `--refit --body NOVO.blend` | veste as peças salvas em outro corpo (saída em `work/clothes/refit`) |
| `--validate` | confere manifestos, conjuntos e licenças |
| `--make-test-body DIR` | cria um corpo 5% mais alto e 10% mais largo |
| `--outfit tshirt` | veste outro conjunto |
| `--refit --assets DIR` | veste no corpo novo as peças salvas em `DIR` |
| `--only a,b` · `--with-lower X.mhclo` | só algumas peças · peça CC0 como camada de baixo |
| `--out DIR` · `--stage geo` · `--no-render` · `--no-save` | rodadas de teste |

O `body_maps.npz` precisa estar ao lado do corpo (ou em `--maps`). Precisa do MPFB e de `work/props/*.blend`.

## Como adicionar uma peça

1. **Procure antes uma peça CC0** nos pacotes do MakeHuman. Leia os arquivos: há pacotes "CC0" com peças AGPL.
2. Crie `wardrobe/<id>/garment.py` com: `ID`, `OBJECT`, `MATERIAL`, `SLOT`, `LAYER`, `BUDGET`, `COLOUR`, `ROUGH`,
   `SHADER`, `LICENCE`, `TUCK`, `EASE_CM`, `OFFSET_MM`, `gaps(z)`, `build(body, shoes)` e
   `paint(mesh, info, trees)`.
3. `build` devolve `(Mesh, info)`. Trabalhe no **quadro de projeto** (abaixo), só a partir do corpo, nunca de outra
   peça. `info["base"] = (vértices, faces)` marca a peça propriamente dita quando há remendos soltos; se os remendos
   precisam de ajuste depois de um `--refit`, declare `after_refit(mesh, base)` (bolsos do `jeans_blue`).
   **Peça de biblioteca:** declare `LIBRARY = "source/x.mhclo"` e `SOURCE = dict(kind="library", author, url,
   licence, credit)`; o `clothes.py` ajusta a malha ao corpo com o MPFB, passa pelo corte (abaixo) e a leva ao quadro de
   projeto, com as UVs da peça; a peça não declara `build`. Exemplo: `tshirt_grey`. Para o corte,
   declare `CUT = dict(TYPES["<tipo>"])` e pinte com `knit_paint`; a peça não precisa de código de geometria.
   Manga: `SLEEVES = True`; manga longa: também `FOREARM = True` (mantém os pesos do antebraço).
4. Porta de silhueta: `--only <id> --mode clay --no-save --stage geo`.
5. `paint` monta um `Atlas` e pinta altura, cor, rugosidade (veja `jeans_blue`).
6. Acrescente a peça a um conjunto, rode o comando completo, olhe os renders e `stats.json`, rode `wardrobe_test.py` e depois `--validate`.

## Corte de peças de biblioteca

`tailor()` em `wardrobe.py` recorta a camisa ajustada pelo MPFB segundo uma linha da tabela `TYPES`
(`fitted_tank`, `tshirt`, `shirt`, `sweater`, `hoodie`): folga no peito, na cintura e no punho (m), altura da barra,
comprimento da manga (em braços superiores; 1 = cotovelo, 1,88 = quase o punho) e largura da gola. Passos: refino;
manga como tubo sobre os ossos do braço; tronco caindo reto do peito e das escápulas; barra nivelada; gola; alisamento
do peito e dos ombros; dobras; bordas com espessura. A suavização do peito não toca as mangas (o corpo usado nela não
tem braços).

## Marcos do corpo

`Fit` usa vértices fixos da malha base hm08 (tornozelo, joelho, gancho, cintura, peito, axila, pescoço). As alturas
são remapeadas por trechos e larguras e profundidades são escaladas, levando qualquer corpo ao quadro de projeto; a
peça é gerada ali e devolvida ao corpo. No corpo atual a transformação é a identidade.

## Camadas e folgas

| Camada | `LAYER` | Distância da pele onde se sobrepõem |
|---|---:|---|
| pele | 0 | |
| `lower` | 10 | até 6,5 mm sob a camada de cima (passantes e botão até 7 mm) |
| `upper_inner` | 20 | 9,5 a 10,5 mm |
| `upper_outer` | 30 | 14 mm ou mais (ainda sem peça) |

Slots: `upper_inner`, `upper_outer`, `lower`, `feet`, `neck`, `head`. Uma peça por slot no conjunto.

## Pele escondida

Cada `hidden.npz` marca os vértices a pelo menos 15 mm para dentro das aberturas daquela peça (os pés são dos tênis).
`body_parts.blend` é o corpo sem cortes dividido em partes `AV_Body_<região>__<peças>`, com posições, normais e pesos
iguais nas bordas. As regiões vêm de `avatar/data/body_index.npz` (contrato do corpo). O conjunto esconde toda parte
cujo nome cite uma das suas peças (propriedade `hidden_by`), o que equivale às máscaras; `hides` no manifesto lista
as partes da peça. Acrescentar uma peça pede gerar as partes de novo.

## Pesos e correções

Pesos por `ClothesService.interpolate_weights` do MPFB, mais correções nomeadas: média com os vizinhos, remendos
seguem o pano de baixo, uma perna ignora a outra, o tronco ignora antebraços, a cintura segue a coluna, 4
influências. Sobre os ombros a peça de cima copia o peso da pele logo abaixo (`follow_skin`); cavas sem manga têm os
pesos suavizados (`even_armholes`) para a borda levantada não serrilhar; `shoulder_ease` dá folga na alça e no cós.

**Correções de pose:** corpo e roupas usam as mesmas chaves `cor_*` ([CORRECTIVES.md](CORRECTIVES.md)).
`garment_keys` chama `correctives.transfer` em cada peça (só ficam as que movem 0,3 mm ou mais: 4 no jeans, 6 em cada peça de cima; valor 0, guardadas no `.blend` e no GLB). Nas peças de cima
os deslocamentos são suavizados e `cor_hip_l/r` recebem um resto (`lap`): com o quadril dobrado a frente do pano sobe
sobre a coxa em vez de atravessá-la. Peça não tem chave de pose própria. `build.py` mantém as chaves e só liga os
drivers.

## Testes

Um comando, no `AV_Rig` com as chaves acionadas pelos drivers (repouso, `reference`, `sit`, `arms_up`, `stride`,
`squat`, `twist` e um quadro a cada 5 dos clipes em `avatar/motion`, lidos na hora):

```sh
avatar/scripts/blender.sh --python avatar/scripts/wardrobe_test.py               # avatar/wardrobe, sai 1 se falhar
avatar/scripts/blender.sh --python avatar/scripts/wardrobe_test.py -- --lod 2    # malhas dos GLB LOD2
```

Opções: `--wardrobe DIR`, `--outfit`, `--step`, `--only`, `--render` (imagens), `--keys none|transfer`, `--write`
(grava `checks.poses`, `checks.clips` e `correctives` no manifesto). Duas contagens em pixels, por 8 câmeras, meta 0:
`poke`, pele fora do pano que está logo abaixo (com a pele escondida já removida); `through`, camada de baixo
atravessando a de cima a mais de 12 mm de uma borda. Saídas em `work/clothes/posetest` (`report_*.json`,
`where_*.npz`, `through_*.json`). O `clothes.py` não testa poses.

**Lacuna:** os `checks.clips` de `jeans_blue`, `tank_black` e `tshirt_grey` guardam hashes de versões antigas de `idle_relaxed` e `wave_right` (o aceno registrado é uma versão mais curta, de 75 quadros, testada só até o quadro 73). As versões atuais desses dois clipes não foram testadas com as peças: rode de novo `wardrobe_test.py -- --write`.

## Manifesto (`schema` 1)

`id`, `object`, `slot`, `layer`, `body{topology, built_on, refit}`, `blend`, `base`, `offset_mm`, `tuck`, `hides`,
`hides_file`, `ease_cm`, `materials`, `variants`, `correctives`, `lods`, `budget`,
`source{kind, author, url, licence, credit}`, `checks{date, rig, clips, poses, glb}`.

## Licenças

Terceiros: só CC0, e a peça mantém licença, autor e URL da origem. Peças próprias (sem malha, textura ou molde de
terceiros): `LicenseRef-Avatar-Project`, autor `avatar project`, nota `licence not chosen yet`; a licença **ainda não
foi escolhida** pelo dono do projeto. `--validate` lê o texto de cada `.mhclo`, `.obj`, `.mhmat`, `garment.py` e
`source.md` da pasta da peça e recusa licença vazia ou fora da lista. `LicenseRef-Avatar-Project` só passa quando o
manifesto diz `kind: own` sem URL nem crédito. Também confirma a recusa das três peças AGPL conhecidas quando estão em
`work/clothes/audit/dl`. Os arquivos em `source/` são conferidos quando a peça é gerada.

## Limites

- Os geradores têm cotas em metros no quadro de projeto; o gancho, o peito e as costas usam só as larguras em
  tornozelo, joelho, quadril e axila.
- A barra da regata é nivelada e a cintura do jeans sobe 2 cm atrás: a cobertura é de cerca de 3 cm na frente e 5 cm
  atrás.
- O fone é assentado por conjunto, sem cruzar pele nem pano (`stats.json`, `phones_overlap`); peça nova pede novo ajuste.
- Depois de um `--refit`, a barra do jeans ainda fica um pouco irregular na frente do tênis (o forro aparece).
- Só peças com `SLEEVES = True` têm a pele do braço mascarada, testada e usada nas correções.
- O corte foi provado em camiseta e suéter; `shirt`, `hoodie` e `fitted_tank` ainda não têm peça.
- No suéter de teste os ombros ainda mostram o volume do músculo.
- Nos GLB (LOD0 a LOD2) as chaves `cor_*` vão como morphs com peso 0: quem exibe precisa acioná-las por
  `avatar/data/correctives.json`. As 12 chaves não cobrem braço abaixo do repouso, extensão da perna nem torção.
- Os pesos do corpo entram nas peças pela pele; ajustes presos a vértices auxiliares da malha base ficam com os do MPFB.

## Exportação GLB

```sh
avatar/scripts/blender.sh --python avatar/scripts/rig.py -- --body avatar/work/body/body.blend \
  --out <dir>/rig.blend --skeleton <dir>/skeleton.json        # sem tocar em data/skeleton.json
cp avatar/work/body/body_maps.npz <dir>/
avatar/scripts/blender.sh --python avatar/scripts/wardrobe_glb.py -- --rig <dir>/rig.blend
node avatar/scripts/validate_glb.mjs avatar/wardrobe/<id>/<id>.glb --skip clips,loop,height
```

Um GLB por peça, todos no `AV_Rig` congelado (63 ossos), mais `_lod1` e `_lod2` (Decimate, texturas reduzidas, normais do LOD0 por Data Transfer, mesmas chaves `cor_*`; mapas em WebP). O
conjunto é a lista de arquivos exibidos; a pele a esconder está em `hidden.npz`/`hides`. Variante de cor é só um mapa
de cor extra (`variants` no manifesto): regata branca, camiseta azul-marinho, jeans preto.

O ajuste do fone por conjunto fica no item `headphones` de `outfits/<id>.json` (`offset_from_neck_m`, relativo ao
vértice 815, e `rotation_x_deg`); há um GLB do fone por conjunto (`headphones.glb`, `headphones_tshirt.glb`;
`outfit_glb` no manifesto).
