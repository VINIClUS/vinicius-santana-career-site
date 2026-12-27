# Guarda-roupa do avatar

Cada peça é independente: tem pasta, amarração ao corpo, máscara de pele, correções de pose, licença e manifesto.

```
avatar/scripts/wardrobe.py          comum: marcos do corpo, malha, bake, amarração, pesos, poses, testes, licenças
avatar/scripts/clothes.py           veste um conjunto, testa e renderiza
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
| `--body avatar/work/body/body.blend` | gera, assa, amarra, pesa, testa e salva |
| `--refit --body NOVO.blend` | veste as peças salvas em outro corpo (saída em `work/clothes/refit`) |
| `--validate` | confere manifestos, conjuntos e licenças |
| `--make-test-body DIR` | cria um corpo 5% mais alto e 10% mais largo |
| `--outfit tshirt` | veste outro conjunto |
| `--refit --assets DIR` | veste no corpo novo as peças salvas em `DIR` |
| `--only a,b` · `--with-lower X.mhclo` | só algumas peças · peça CC0 como camada de baixo |
| `--out DIR` · `--stage geo` · `--no-render` · `--no-pose` · `--no-save` · `--no-correctives` | rodadas de teste |

O `body_maps.npz` precisa estar ao lado do corpo (ou em `--maps`). Precisa do MPFB e de `work/props/*.blend`.

## Como adicionar uma peça

1. **Procure antes uma peça CC0** nos pacotes do MakeHuman. Leia os arquivos: há pacotes "CC0" com peças AGPL.
2. Crie `wardrobe/<id>/garment.py` com: `ID`, `OBJECT`, `MATERIAL`, `SLOT`, `LAYER`, `BUDGET`, `COLOUR`, `ROUGH`,
   `SHADER`, `LICENCE`, `TUCK`, `EASE_CM`, `OFFSET_MM`, `CORRECTIVES`, `gaps(z)`, `build(body, shoes)` e
   `paint(mesh, info, trees)`.
3. `build` devolve `(Mesh, info)`. Trabalhe no **quadro de projeto** (abaixo), só a partir do corpo, nunca de outra
   peça. `info["base"] = (vértices, faces)` marca a peça propriamente dita quando há remendos soltos; se os remendos
   precisam de ajuste depois de um `--refit`, declare `after_refit(mesh, base)` (bolsos do `jeans_blue`).
   **Peça de biblioteca:** declare `LIBRARY = "source/x.mhclo"` e `SOURCE = dict(kind="library", author, url,
   licence, credit)`; o `clothes.py` ajusta a malha ao corpo com o MPFB e chama `build(body, shoes, mesh)` com ela no
   quadro de projeto, com as UVs da peça. Exemplo: `tshirt_grey`.
4. Porta de silhueta: `--only <id> --mode clay --no-pose --no-save --stage geo`.
5. `paint` monta um `Atlas` e pinta altura, cor, rugosidade (veja `jeans_blue`).
6. Acrescente a peça a um conjunto, rode o comando completo, olhe `sheet.png` e `stats.json`, depois `--validate`.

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
influências. Correções de pose viram shape keys (`reference`, `sit`, `squat`, `stride`, `arms_up`, `twist`), calculadas para cada
corpo. O rig de teste é o padrão do MPFB; o rig final `AV_Rig` ainda não é usado.

## Testes

Poses: `reference`, `sit`, `arms_up`, `stride`, `squat`, `twist` (e repouso). Por pose, com o conjunto e com cada
peça sozinha (`stats.json`):

| Campo | Significado | Meta |
|---|---|---|
| `rays_near_openings` | vértices de pele à mostra perto das aberturas (raio de 80 mm) | 0 |
| `rays_masked_skin` | idem em pele escondida (não aparece) | informativo |
| `lower_through_upper_px` | pixels da camada de baixo atravessando a de cima | 0 |
| `skin_px_poke_visible` | pixels de pele que atravessa o pano, vistos por 8 câmeras | 0 |
| `skin_px_opening` | pele vista por dentro da gola ou das cavas | informativo |
| `skin_px_poke_uncut` | o mesmo, com o corpo sem recorte | informativo |

Pele a menos de 2,5 mm de uma abertura não é contada.

## Manifesto (`schema` 1)

`id`, `object`, `slot`, `layer`, `body{topology, built_on, refit}`, `blend`, `base`, `offset_mm`, `tuck`, `hides`,
`hides_file`, `ease_cm`, `materials`, `variants`, `correctives`, `lods`, `budget`,
`source{kind, author, url, licence, credit}`, `checks{date, poses, glb}`.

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
- O fone encosta na gola da regata (contagem em `stats.json`, `phones_overlap`).
- Só peças com `SLEEVES = True` têm a pele do braço mascarada, testada e usada nas correções.
- Depois de um `--refit`, a barra do jeans fica irregular na frente do tênis (o forro aparece).
- Peças da biblioteca usadas por `--with-lower` não recebem correções de pose.
- Variantes de cor, LODs e exportação GLB ainda não existem.
