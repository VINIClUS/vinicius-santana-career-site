# Avatar 3D

Personagem estilizado para animação e ilustração. **Não é usado pelas páginas do site.** Há duas versões:

| Versão | Onde está | Estado |
|---|---|---|
| **MetaHuman** | só no computador do dono (`avatar/local/`, ignorado pelo git) | atual; ver `docs/METAHUMAN.md` |
| **MakeHuman/MPFB** | neste diretório | alternativa aberta, sem novos ajustes; é dela que trata o resto deste arquivo |

Os arquivos do MetaHuman ficam fora do git enquanto o repositório for público. Fotos de referência nunca entram aqui.
Cada módulo tem o seu documento; a montagem só os junta.

## Do clone limpo até a montagem

`avatar/work/` e os `.glb` das roupas ficam fora do git (`wardrobe_glb.py` refaz os segundos). Gere nesta ordem, da raiz do repositório (`B=avatar/scripts/blender.sh`).
**A sequência ainda não foi rodada num clone limpo**; ela vem da leitura dos scripts.

1. **MPFB 2.0.18 no perfil isolado.** `blender.sh` usa `avatar/work/blender_user`. Baixe o zip da extensão e instale:
   `$B --command extension install-file -r user_default --enable <mpfb.zip>`.
2. **Pacotes de *targets*** `faceunits01` e `visemes02` (MakeHuman, CC0), descompactados de modo que os arquivos
   fiquem em `avatar/work/body/packs/<pacote>/targets/<grupo>/*.target`.
3. **Corpo:** `$B --python avatar/scripts/body.py` → `work/body/`. Na primeira vez, `face.py` baixa
   `makehuman_system_assets_cc0.zip` para `work/face/dl/` (precisa de rede). O comando também **reescreve
   `avatar/textures/face_*.png`**, que estão no git.
4. **Cabelo:** `$B --python avatar/scripts/hair.py` → `work/hair/` (lê `work/body/`). Grava também
   `work/hair/scalp_mask.npz`, que `face.py` usa para sombrear o couro cabeludo. No passo 3 a máscara ainda não
   existe, então as texturas saem sem essa sombra: restaure as versionadas com
   `git checkout -- 'avatar/textures/face_*.png'`.
5. **Tênis e fone:** `$B --python avatar/scripts/shoes.py` e `$B --python avatar/scripts/headphones.py` → `work/props/`.
6. Roupas (`avatar/wardrobe/`) e clipes (`avatar/motion/`) já vêm no git. Refazer: `CLOTHES.md` e
   `avatar/motion/rebuild.sh`.
7. Montar e renderizar (abaixo).

**Lacuna conhecida:** `build.py` exige o sha256 exato de `body.blend` anotado em `avatar/data/skeleton.json` e
`body_maps.npz`. Um `body.blend` regerado não sai byte a byte igual, então num clone limpo a montagem deve parar
até que se congele o esqueleto de novo (`rig.py --freeze`, que muda o hash e obriga a refazer os clipes).

## Montar, renderizar, conferir

Da raiz do repositório:

```sh
B=avatar/scripts/blender.sh
$B --python avatar/scripts/build.py                                   # avatar/work/assembly/avatar.blend
$B --python avatar/scripts/build.py -- --outfit tshirt --out avatar/work/assembly/avatar_tshirt.blend
$B --python avatar/scripts/render_sheet.py                            # pose parada de data/poses/relaxed.json
$B --python avatar/scripts/check_assembly.py                          # avatar/work/assembly/checks.json
```

Exportar o GLB (clipes e corretivos incluídos, pele escondida apagada, malhas já trianguladas; o `.blend` não muda):

```sh
$B --python avatar/scripts/export.py -- avatar/work/assembly/avatar.blend          # avatar.glb ao lado
node avatar/scripts/validate_glb.mjs avatar/work/assembly/avatar.glb --max-mb 25 \
  --clips idle_relaxed,walk_relaxed_inplace,typing_seated,wave_right \
  --loop idle_relaxed,walk_relaxed_inplace,typing_seated
```

O limite do LOD0 é 25 MB; o padrão do validador (10 MB) não vale para ele. Reimportar o GLB no Blender mostra um
triângulo escuro no braço que não está no arquivo (provavelmente o importador refaz mal as normais sobre triângulos muito finos); o
three.js desenha as normais como estão.

`build.py` só lê as entradas e para se o corpo (2.1.0) ou o rig (`93918b2c02a76d19`) não forem os congelados.
`--no-transfer` monta sem os corretivos nas roupas.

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

| Documento | Assunto |
|---|---|
| `docs/DECISOES.md` | por que cada ferramenta e estilo foi escolhido |
| `docs/METAHUMAN.md` | versão atual, só local |
| `docs/BODY.md`, `docs/CORRECTIVES.md`, `docs/MASTER.md` | corpo, corretivos de pose, malha de alta resolução |
| `docs/FACE.md`, `docs/HAIR.md` | rosto e cabelo |
| `docs/WARDROBE.md`, `docs/CLOTHES.md` | contrato do guarda-roupa e as peças |
| `docs/MOTION.md`, `motion/licences/` | animações e créditos |

Os documentos dos módulos descrevem a versão MPFB. Alguns citam arquivos de `avatar/work/` (testes e avaliações) que
não foram guardados.
