# Regata preta, jeans azul e camiseta cinza

Peças do guarda-roupa. Comandos, estrutura, testes e licenças: ver [WARDROBE.md](WARDROBE.md).

| Peça | Objeto | Origem | Triângulos | Limite | Atlas |
|---|---|---|---:|---:|---|
| `jeans_blue` | `AV_Jeans` | própria | 13.476 | 18.000 | cor e normal 2048, ORM 1024 |
| `tank_black` | `AV_Tank` | própria | 7.064 | 10.000 | cor e normal 1024, ORM 512 |
| `tshirt_grey` | `AV_TShirt` | CC0, Elvaerwyn | 9.784 | 10.500 | cor e normal 1024, ORM 512 |

Conjuntos: `default` (regata) e `tshirt` (camiseta), ambos com jeans, tênis e fone.

## Método das dobras

As dobras grandes são geometria, com perfil "crista + vale". No jeans (`folds_leg`), cada dobra é um arco com altura,
ângulo, largura e inclinação próprios, diferentes em cada perna, sem anéis fechados. Abaixo da canela são três por
perna (`STACKS`: peito do pé, uma mais macia acima, calcanhar), duas no joelho (`KNEE`), e a perna é um tubo reto do
joelho à barra (`LOWER`, 45 a 48 cm de contorno); há ainda a linha de arrasto na frente, bigodes e assento. Na regata (`folds_tank`): vincos curtos na cintura, mais fortes nos
lados, e linhas de tensão da axila ao peito. As pequenas são um campo de altura em numpy, virado em normal map.

Uma simulação com o Cloth do Blender foi testada uma vez na regata (30 quadros): moveu o pano 1,0 mm em média, não criou
vincos úteis e deixou um lado irregular. Ficaram as dobras modeladas.

## Materiais

`AVM_Denim`: base `2A3A57`, desbotado até `57698A`, sarja discreta, pesponto `625D59` com passo de 4,3 mm, travetes.
`AVM_Tank`: malha lisa `171717` com sheen; canelado só nas golas e cavas; barra de 20 mm com duas fileiras.
`AVM_TShirt`: malha fina mescla `7C7F84` (mesma escala de trama da regata, `KNIT`), pintada sobre as UVs da peça de origem.

## Parâmetros

| Peça | Parâmetros |
|---|---|
| regata | `tank_ease`, `WAIST_GAP`, `hem_z`, `arm_z`, `neck_*`, `strap_out`, `arm_mid` |
| jeans | `jeans_ease`, `waist_*`, `split_z`, `hem_*`, `LEG_R`, `STACKS`, `KNEE`, `LOWER` |

## Ainda por fazer

Exportação e teste com os clipes feitos (veja [WARDROBE.md](WARDROBE.md)). Os clipes ainda mudam: rodar
`wardrobe_test.py` de novo depois de cada versão deles.
