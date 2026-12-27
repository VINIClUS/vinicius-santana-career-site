# Master de escultura (corpo e cabeça) e mapas do LOD0

Responde à ordem 5 do `judge6`: braços lisos como tubos. `body.blend`, `AV_Body` e os hashes do corpo não mudam.

## Reconstrução

```bash
# Python com numpy, scipy, trimesh e rtree; chama o blender.sh para as duas etapas do Blender
<python> avatar/scripts/master.py
```

Entradas: `avatar/work/body/{body.blend, body_maps.npz}` e `avatar/work/body/shape/{in.npz, scan.npz}` (como gerar: `BODY.md`).

| Saída | Conteúdo |
|---|---|
| `avatar/work/master/master.blend` (local, 11 MB) | `AV_Body_Master`: *multires* de 2 níveis sobre o `AV_Body`, 792 672 triângulos |
| `avatar/textures/body_normal.png` | normal em espaço tangente, 2048, UV `UVMap` do `AV_Body` |
| `avatar/textures/body_ao.png` | oclusão de curto alcance (25 mm), 1024 |
| `avatar/textures/body_tint.png` | camada RGBA de cor para cotovelos e nós dos dedos (alfa até 0,30), 1024 |

O `COMMON.md` não fixa limite de textura. Os três arquivos somam cerca de 2,7 MB.

## Método

1. **Encaixe no scan.** O `master.py` refaz o `scan_fit` do `body_shape.py` e para antes de repousar o corpo, ficando no espaço do scan CC0 (Blender Studio, *Body Male - Realistic*, nível 2).
2. **Relevo.** A altura do scan é filtrada em faixa (músculos, clavícula) e somada pelas normais, com ganho 0,95 e teto suave de 3,5 mm. Cotovelos e a parte de trás das axilas recebem uma versão mais lisa.
3. **Base sem mudar o LOD0.** A superfície é a Catmull-Clark corrigida para passar exatamente pelos vértices do `AV_Body`; as bordas abertas seguem a poligonal do LOD0.
4. **O que o scan não cobre** (o encaixe exclui mãos, pés e cabeça) é feito por regra, a partir das articulações e dos pontos do rosto: tendões, nós dos dedos, punho, esternocleidomastóideo, laringe, relevo da orelha.
5. **Suavizações:** faixa sob o queixo (até 1,4 mm); vinco onde as faces subdivididas do `AV_Body` encontram as demais (era a linha na base do pescoço). Em volta da asa do nariz o mapa normal fica plano e a AO é clareada, para preservar a correção de normais do `face.py` e não desenhar a linha.
6. **Poros e linhas dos lábios** são *bump* procedural no material do master e entram no mapa de normais.
7. **Bake sem raios entre malhas:** normal em espaço de objeto do master nas próprias UVs, depois convertida para o espaço tangente do `AV_Body`.

Zerado de propósito: frente da virilha.

## Como o `face.py` usa os mapas

O `face.py` não foi alterado. Trechos propostos, dentro de `paint_skin`:

```python
# antes de save_png("face_color.png", color)
tint = read_png(os.path.join(TEX, "body_tint.png"))
k = size // tint.shape[0]
tint = tint.repeat(k, 0).repeat(k, 1)
color += (tint[..., :3] - color) * tint[..., 3:]

# depois de mat = material("AVM_Skin", ...)
nt, b = mat.node_tree, mat.node_tree.nodes["Principled BSDF"]
t = nt.nodes.new("ShaderNodeTexImage")
t.image = bpy.data.images.load(os.path.join(TEX, "body_normal.png"), check_existing=True)
t.image.colorspace_settings.name = "Non-Color"
n = nt.nodes.new("ShaderNodeNormalMap"); n.uv_map = "UVMap"
nt.links.new(t.outputs["Color"], n.inputs["Color"])
nt.links.new(n.outputs["Normal"], b.inputs["Normal"])
```

Esses trechos não foram executados como código; o teste usou nós equivalentes sobre o avatar montado. A AO foi multiplicada na cor com fator 0,6. Para o glTF, não basta preencher o canal R do `face_orm.png` (hoje 1): o exportador também precisa da entrada de oclusão ligada no material.

## Verificações

- Base do *multires*: vértices e ordem iguais aos do `AV_Body`; erro do *reshape* 0,000 mm.
- Silhueta master × LOD0 (frente, lado, costas, 2000 px): nenhum pixel além de 4,75 mm; a maior parte das diferenças fica dentro de 1 mm. No perfil da cabeça, o que passa de 0,85 mm (178 pixels) está na base do pescoço (z 1,50 a 1,525), não no rosto nem no crânio.
- Costuras de UV com o mapa (ângulo entre as normais dos dois lados): braço p90 2°, tronco 10°, resto da cabeça 6°, boca 13°, mãos 14° (28 arestas acima de 20°), órbitas 80° (atrás do globo ocular).
- Reprodução: AO e cor saem idênticas; no mapa normal pode variar 1 pixel em 1 nível (Cycles).
- Visual: LOD0, LOD0 com mapas e master em luz rasante e de estúdio, e o avatar montado antes e depois.

## Deltoide e bíceps no corpo inteiro

Sim, separam: no render de corpo inteiro do avatar montado (`work/master/dressed_fullarms.png`) o contorno de baixo do deltoide e o volume do bíceps se leem nos dois braços, sem aspecto de fisiculturista. Antes eram um tubo contínuo.

## Limites

- **Triângulos:** o *multires* sobre o `AV_Body` dá 198 mil (nível 1) ou 793 mil (nível 2), não os 450 mil pedidos. Ficou o nível 2.
- Mãos e pescoço são por regra, não vêm do scan; são mais simples que o resto.
- Relevo irregular discreto atrás das axilas e perto do cotovelo, visível em luz rasante.
- **O master não tem joelhos e tem pouco peito e esterno:** o `AV_Body` não tem a pele escondida pela roupa. Uma roupa que mostre essas partes exige um master sobre a gaiola completa.
- Mudanças na cabeça (asa do nariz, orelha) são muito sutis no enquadramento de busto.
- Os mapas valem para este `AV_Body` (corpo 2.1.0). Novo corpo exige rodar de novo.
- O `AV_Body` tem n-gons; o exportador glTF precisa triangular antes de calcular tangentes, e o resultado na web não foi testado.
