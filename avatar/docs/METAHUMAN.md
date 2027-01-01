# Versão atual: MetaHuman (só local)

O personagem em uso é um MetaHuman vestido e animado. **Os arquivos dele não estão neste repositório**, que é público.
Este documento registra o que existe, como foi feito e o que falta. A versão MakeHuman/MPFB, que está no git, continua
como alternativa aberta (ver `../README.md`).

## Por que mudou

O corpo e as roupas da versão MPFB pareciam artificiais, e várias rodadas de ajuste não resolveram. O MetaHuman traz
corpo, pele, olhos e controles de rosto prontos. Dois juízes que não conheciam o trabalho compararam as versões:

| Rodada | MetaHuman | Versão MPFB |
|---|---|---|
| 8 | 5,5 | 4,5 |
| 9 | 6,2 | 5,0 |

A nota 9 pedida no início não foi alcançada. O juiz estimou cerca de 7,5 depois das correções que pediu; elas foram
feitas, mas **a versão final não foi julgada de novo**.

## O que existe em `avatar/local/metahuman/`

| Pasta | Conteúdo |
|---|---|
| `final/` | `character_clips.blend` (texturas embutidas), três GLBs, vídeos dos quatro clipes, visualizador |
| `art/` | 17 imagens em três estilos (3D, desenho, traço), fundo transparente, e as folhas do personagem |
| `head7/` | cabeça e cabelo finais, `expressions.json` |
| `outfit5/` | camiseta, jeans, tênis e fone finais |
| `head/headF.blend` | cabelo sólido usado pelos desenhos |
| `arms4/outfit4.blend` | roupa anterior, usada só para gravar os movimentos |

Os scripts e as fontes ficam em `~/UnrealEngine/MH`, também fora do git.

| GLB | Triângulos | Tamanho | Limite |
|---|---|---|---|
| LOD0 | 148.259 | 19,5 MB | 150 mil / 25 MB |
| LOD1 | 59.318 | 7,7 MB | 60 mil / 10 MB |
| LOD2 | 14.763 | 2,7 MB | 15 mil / 3 MB |

Os três têm os mesmos 132 ossos e os clipes `idle_relaxed`, `walk_relaxed_inplace`, `typing_seated` e `wave_right`, e
passam no `validate_glb.mjs`. LOD1 e LOD2 têm menos visemas.

## Refazer

```sh
~/UnrealEngine/MH/scripts/final/export_mh.py            # GLBs a partir do .blend final
~/UnrealEngine/MH/scripts/final/export_mh.py --build    # monta o .blend antes
~/UnrealEngine/MH/scripts/final/render.sh               # vídeos
python3 avatar/local/metahuman/art/art.py               # imagens 2D
```

A exportação, a montagem e os desenhos (duas das 17 imagens) foram testados sem os arquivos antigos. As versões
intermediárias foram apagadas, então a cabeça e a roupa são o ponto de partida: não há como refazê-las do zero.

Para usar o GLB em three.js: aplique as expressões **depois** de `mixer.update()` e desligue `receiveShadow` nos dentes.

## Limites conhecidos

- **Cabelo:** um furo pequeno perto da risca em uma vista 3/4; a borda da têmpora parece recortada. No LOD2 as pontas
  são irregulares, então ele só serve à distância.
- **Aceno:** alguns pontos de pele atravessam a manga na axila com o braço erguido.
- **Desenhos:** pontas da franja arredondadas e sombras da roupa com borda irregular.
- **Mão no bolso:** o antebraço entra até 25 mm no jeans; não aparece nos ângulos usados.
- A forma da cabeça foi enviada aos servidores da Epic para gerar o MetaHuman, com autorização. Fotos não foram enviadas.

## Licenças

| Item | Licença | O que exige |
|---|---|---|
| MetaHuman (Epic) | termos próprios | **Não publicar o GLB** sem confirmar com a Epic: não achamos texto que permita claramente oferecer o arquivo para download. Imagens e vídeos parecem ter menos risco, também sem confirmação. Não usar em treino de IA |
| Camiseta: Microsoft Rocketbox | MIT | incluir o aviso de copyright |
| Método do jeans: FashionCraft | MIT | incluir o aviso ao distribuir o código |
| Andar: 100STYLE | CC BY 4.0 | crédito obrigatório (`../motion/licences/README.md`) |
| Demais movimentos: Quaternius UAL1 | CC0 | nada |
| Fone e tênis | próprios | licença ainda não escolhida |
