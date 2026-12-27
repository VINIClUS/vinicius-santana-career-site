# Avatar 3D (rascunho)

Personagem estilizado para animação e ilustração. Cada módulo tem o seu documento; a montagem só os junta.

## Montar, renderizar, conferir

Da raiz do repositório:

```sh
B=avatar/scripts/blender.sh
$B --python avatar/scripts/build.py                                   # avatar/work/assembly/avatar.blend
$B --python avatar/scripts/build.py -- --outfit tshirt --out avatar/work/assembly/avatar_tshirt.blend
$B --python avatar/scripts/render_sheet.py                            # renders/ e sheet.png (usa os dois .blend)
$B --python avatar/work/assembly/check.py                             # checks.json (fora do git)
```

`build.py` só lê as entradas e para se o corpo (2.1.0) ou o rig (`93918b2c02a76d19`) não forem os congelados.
`--no-transfer` monta sem os corretivos nas roupas.

### Entradas que não estão no git

| Arquivo em `avatar/work/` | Como gerar |
|---|---|
| `body/body.blend`, `body/body_maps.npz` | `BODY.md`. **Atenção:** o rig está preso ao sha256 deste arquivo; regerar pode exigir novo congelamento (não testado) |
| `hair/hair.blend` | `HAIR.md` |
| `props/shoes.blend`, `props/headphones.blend` | `$B --python avatar/scripts/shoes.py`, idem `headphones.py` (opções não documentadas; não testado aqui) |

## O que há no .blend

| Coleção | Objetos |
|---|---|
| `AV_Rig` | `AV_Rig` (63 ossos) |
| `AV_Body` | `AV_Body` com 12 `cor_*` e as chaves do rosto |
| `AV_Face` | olhos, sobrancelhas, cílios, dentes, língua |
| `AV_Hair` | base, cards, mechas |
| `AV_Outfit` | um conjunto, fone e tênis |
| `AV_Studio` | câmeras `AV_Cam_*` e as luzes `ST_*` de `studio.py` (os nomes são do estúdio) |

- **Clipes:** ações com o nome do clipe (`fake user`). Atribua a ação e o *slot* ao `AV_Rig`. Entram os de
  `avatar/motion/` feitos para este esqueleto e com `checks` no manifesto (testados, **não necessariamente aprovados**; as
  reprovações vão para `avatar.json`). Os objetos de cena da digitação
  (`props.glb`) não são carregados.
- **Pele escondida:** modificador *Mask* `AV_hidden_skin` sobre `AV_Body`; nenhum vértice é apagado ou renumerado.
  Um exportador precisa aplicar essa máscara ou exportá-la à parte.
- **Chaves de pose das roupas** (`reference`, `sit`, `stride`, `arms_up`...): existem, em 0, sem *driver*.
- **Texturas:** caminho relativo; o `.blend` precisa ficar dentro de `avatar/`.

## Documentos

`docs/BODY.md`, `FACE.md`, `HAIR.md`, `WARDROBE.md`, `CLOTHES.md`, `MOTION.md`, `CORRECTIVES.md`, `DECISOES.md`.
