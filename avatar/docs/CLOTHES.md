# Regata preta, jeans azul e camiseta cinza

Peças do guarda-roupa. Comandos, estrutura, testes e licenças: ver [WARDROBE.md](WARDROBE.md).

| Peça | Objeto | Origem | Triângulos | Limite | Atlas |
|---|---|---|---:|---:|---|
| `jeans_blue` | `AV_Jeans` | própria | 13.476 | 18.000 | cor e normal 2048, ORM 1024 |
| `tank_black` | `AV_Tank` | própria | 7.064 | 10.000 | cor e normal 1024, ORM 512 |
| `tshirt_grey` | `AV_TShirt` | CC0, Elvaerwyn | 2.068 | 6.000 | cor e normal 1024, ORM 512 |

Conjuntos: `default` (regata) e `tshirt` (camiseta), ambos com jeans, tênis e fone.

## Método das dobras

As dobras grandes são geometria, com perfil "crista + vale". No jeans (`folds_leg`), cada dobra é um arco com altura,
ângulo, largura e inclinação próprios, diferentes em cada perna, sem anéis fechados: barra empilhada, atrás do joelho,
linha de arrasto na frente, bigodes e assento. Na regata (`folds_tank`): vincos curtos na cintura, mais fortes nos
lados, e linhas de tensão da axila ao peito. As pequenas são um campo de altura em numpy, virado em normal map.

Uma simulação com o Cloth do Blender foi testada uma vez na regata (30 quadros): moveu o pano 1,0 mm em média, não criou
vincos úteis e deixou um lado irregular. Ficaram as dobras modeladas.

## Materiais

`AVM_Denim`: base `2A3A57`, desbotado até `57698A`, sarja discreta, pesponto `76654F` com passo de 4,3 mm, travetes.
`AVM_Tank`: malha lisa `171717` com sheen; canelado só nas golas e cavas; barra de 20 mm com duas fileiras.
`AVM_TShirt`: malha mescla `7C7F84`, pintada sobre as UVs da peça de origem.

## Parâmetros

| Peça | Parâmetros |
|---|---|
| regata | `tank_ease`, `WAIST_GAP`, `hem_z`, `arm_z`, `neck_*`, `strap_out`, `arm_mid` |
| jeans | `jeans_ease`, `waist_*`, `split_z`, `hem_*`, `LEG_R`, `STACKS`, `KNEE` |

## Ainda por fazer

Exportação (uma pele, uma malha por peça, uma variante de cor, LOD1 e LOD2), com o corpo congelado.
