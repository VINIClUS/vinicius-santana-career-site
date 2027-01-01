# Corretivos do avatar (`cor_*`, sobre o AV_Rig 1.0)

Ordem 10 da ficha do corpo. São 12 shape keys sobre o corpo congelado 2.1.0; `body.blend` e os hashes dele não mudam.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `avatar/scripts/correctives.py` | `apply`, `transfer`, `weights`, `--build`, `--check` |
| `avatar/data/correctives.npz` | deltas em repouso sobre a pele inteira (patch de cerca de 6 mil vértices) |
| `avatar/data/correctives.json` | por chave: `bone`, `axis`, `start`, `full` (graus) |

Chaves: `cor_{shoulder_side,shoulder_fwd,elbow,hip,knee,fist}_{l,r}`. Todas são salvas com valor 0.

Peso de cada chave: `clamp((ângulo - start) / (full - start), 0, 1)`. O ângulo é o do driver `SWING_TWIST_Y` do Blender: em X ou Z, `2·asin` da componente do swing. O `rig.py` cria os drivers a partir do JSON e o `retarget.py` grava os pesos por quadro em `morphs` no manifesto de cada clipe. Cotovelo começa em 20° e joelho em 30° porque a rampa linear desde 0° inflava o volume a meio caminho.

## Uso

```python
import correctives
correctives.apply()          # em todo AV_Body do arquivo (o rig.py já chama)
correctives.transfer(roupa)  # a mesma correção numa roupa presa ao corpo
```

```bash
# precisa de um blend com o AV_Rig e de avatar/work/body/body_maps.npz
avatar/scripts/blender.sh RIG.blend --python avatar/scripts/correctives.py -- --build --check
```

`apply` casa os vértices pela posição em repouso (0,5 mm). `--build` reescreve os dois arquivos de dados; duas execuções seguidas deram o mesmo resultado. Depois de outro congelamento do corpo ou do rig, rodar `--build` de novo.

## Método

Para cada junta, na pose de solução, foram comparados LBS, dual quaternion, Corrective Smooth e as combinações. O melhor resultado passa por um ajuste por script (relaxar faces viradas, devolver volume) e volta ao repouso pelo inverso da matriz de skin. O ombro ganha um alisamento extra na pose de braços para cima; o punho, o relevo dos nós dos dedos.

## Roupas: proposta de um só mecanismo

A roupa usa os **mesmos nomes, curvas e drivers** do corpo. `transfer(o)` copia o delta do ponto mais próximo da pele (baricêntrico, inteiro até 3 cm, zero a partir de 6 cm) e omite chaves que moveriam menos de 0,3 mm.

As chaves de pose inteira do `wardrobe.py` (`sit`, `squat`, `arms_up`, `twist`, `stride`, `reference`) são resolvidas no rig do MPFB e não têm driver. Proposta: aplicar `transfer` primeiro e, se ainda sobrar pele aparecendo, resolver só o resíduo no AV_Rig por cima. O `wardrobe.py` não foi alterado.

Teste nas roupas atuais (vértices cobertos em que a pele atravessa o tecido: sem chaves / só no corpo / nos dois):

| Peça e pose | Vértices |
|---|---|
| camiseta, `armsup` | 4 / 125 / 0 |
| camiseta, `armfwd90` | 16 / 783 / 10 |
| camiseta, `arm90` | 2 / 36 / 0 |
| jeans, `seated` | 2 / 93 / 2 |
| jeans, `knee90` | 0 / 45 / 0 |

Chave só no corpo piora. **Quem exportar roupa precisa chamar `transfer`.** As roupas estavam sendo alteradas em paralelo, então vale repetir o teste com as finais.

## Resultados (`--check`)

Faces viradas por lado (pele inteira), antes e depois:

| Pose | Antes | Depois |
|---|---|---|
| `armsup` | 1/1 | 0/0 |
| `arm90` | 1/1 | 0/0 |
| `armfwd90` | 14/14 | 0/0 |
| `hip90` | 4/0 | 0/0 |
| `seated` | 1/1 | 0/0 |
| `step` | 0/1 | 0/0 |

- Todas as poses de teste, inclusive as de meio ângulo: 0 viradas.
- Volume de cotovelo e joelho: de 0,79–0,82 para 0,986–1,02 do repouso.
- Alongamento das arestas: percentil 5 no mínimo 0,79; percentil 0,5 no mínimo 0,55 (punho fechado).
- A face virada no aceno de cabeça (`nod`) não aparece no AV_Rig nem antes dos corretivos.
- GLB do AV_Body: 8 304 976 → 8 401 404 bytes (+96 KB).

## Limites

- **Clipes ainda têm faces viradas** (antes → depois, esquerda/direita): `typing_seated` 29/29 → 24/24 no quadro 0, 25/26 no 60, 18/23 no 120; `wave_right` 1/20 → 1/2 no 28, 1/12 → 1/1 no 40, 1/0 sem mudança no 15. No `typing` sobram a axila com o braço abaixo do repouso (não há chave para braço abaixado) e algumas faces na dobra interna do cotovelo com o antebraço torcido.
- A dobra interna do joelho ainda se interpenetra um pouco a 90° (ponto escuro no render, antes e depois).
- No punho a mudança é pequena. O buraco em anel entre polegar e indicador é da pose.
- Os renders com material final usam as roupas provisórias; as bordas serrilhadas de alça e cava são delas e aparecem antes e depois.
