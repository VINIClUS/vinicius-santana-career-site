# Decisões de ferramentas e estilo

Registro das escolhas do avatar 3D, em ordem de decisão. Medidas pessoais e fotos de referência ficam fora do
repositório. As seções até "Andar" tratam da versão MPFB; a última registra a troca para o MetaHuman.

## Estilo: *stylized realism*

**Decisão (26/12/2026):** anatomia crível com estilização leve, entre o rosto fiel às fotos e o cartoon.

| Aspecto | Escolha |
|---|---|
| Critério | Estética e humanidade em primeiro lugar, depois semelhança; as medidas da cabeça podem mudar |
| Idade aparente | 21 a 24 anos |
| Olhos | De 0 a 8% maiores que o real, o que parecer mais natural |
| Mandíbula | Masculina e definida, com canto arredondado |
| Identidade | Rosto longo, sobrancelhas grossas e baixas, nariz quase reto, pinta no lado esquerdo do personagem |
| Cabelo | Risca no meio, franja aberta para os lados, laterais e nuca afinadas |
| Luz | Estúdio suave único em `avatar/scripts/studio.py` |

**Motivo:** proporções reais com olhos pequenos envelheceram o personagem em duas avaliações independentes. O cartoon (olhos 16,5% maiores) rejuvenesceu, mas o usuário o achou estranho e ele se afastou da pessoa. Por isso as medidas pessoais viraram ponto de partida, não regra.

## Ferramentas

| Ferramenta | Decisão | Motivo |
|---|---|---|
| Blender 5.3.1 | Adotado | Já instalado; execução por script, sem interface |
| MCP oficial do Blender Lab 1.0.3 | Adotado | Mesma versão do add-on já instalado; só leitura na sessão do usuário |
| MPFB 2.0.18 (MakeHuman) | Adotado | Base anatômica, topologia para animação, pesos e expressões; assets CC0 e nenhuma restrição sobre o resultado, segundo a licença do projeto |
| KeenTools FaceBuilder 2026.4.0 | Adotado para a forma do rosto | Ajusta uma cabeça às fotos; só a forma é transferida para a malha do MPFB |
| Escultura no Blender | Adotada no master | Detalhe para o modelo de ~1M de triângulos e para os mapas |
| MB-Lab | Rejeitado | Descontinuado em 2024; personagens exportados ficam sob AGPL, segundo as fontes consultadas |
| `mcp-for-blender` (comunidade) | Rejeitado | Conflita em porta e nome com o oficial |
| Human Base Meshes da Blender Studio | Adotado como alvo do corpo | Corpo escaneado; CC0 na página de arquivos de demonstração do blender.org e nos metadados |
| trimesh (`nricp_amberg`) | Adotado | Ajuste não rígido entre malhas; licença MIT |
| Roupas do MPFB/MakeHuman (MHCLO) | Adotado | Encaixe e pesos das roupas; só peças CC0, com verificação por arquivo, pois três peças dos pacotes trazem texto AGPL |
| Tecido do Blender (Cloth) | Uso pontual | Fonte de dobras em malhas leves; costurar moldes planos não fechou e o jeans simulado perdeu as dobras da barra |
| Marvelous Designer | Rejeitado | No Linux, só na versão corporativa, segundo a pesquisa do auditor |
| Esqueleto padrão do MPFB, reduzido a 63 ossos | Adotado | Pesos CC0; um só esqueleto para corpo, roupas, cabelo e LODs |
| Rigify | Adotado | Controles de animação, nativo do Blender; os movimentos são gravados no esqueleto de exportação |
| Biblioteca Quaternius | Primeira fonte de movimentos | CC0 |
| 100STYLE | Segunda fonte de movimentos | CC BY 4.0, exige crédito |
| Mixamo, ActorCore, Rokoko, Bandai-Namco | Rejeitados | As licenças não servem para um GLB em repositório público, segundo o auditor |
| Wiggle Bones 1.2.0 e three-vrm-springbone | Previstos | Movimento secundário gravado (GPL-3) e ao vivo na web (MIT) |

### FaceBuilder: condições de uso

- Teste gratuito de 15 dias, com termos aceitos por delegação do usuário. Sem compra, conta ou chave.
- O contrato permite publicar o resultado e o uso comercial no teste, e exige direitos sobre as fotos.
- As fotos são processadas localmente, com a rede do processo bloqueada.
- A malha do FaceBuilder e texturas com pixels das fotos não entram no repositório.
- O projeto não depende da ferramenta depois do teste: a forma fica gravada na nossa malha.

## Método de trabalho

1. **Ferramenta pronta primeiro.** Recurso nativo do Blender, depois add-on mantido ou asset de licença livre, depois um script curto que os conecta. Fazer à mão só quando nada servir, com o motivo registrado.
2. **Especialista antes da execução.** Um auditor define alvos e ordens de serviço com teste: cabeleireiro (cabelo), anatomista (corpo), alfaiate (roupas) e animador com biomecânica (movimento).
3. **Etapas com aprovação.** Silhueta, forma, detalhe e material, nessa ordem.
4. **Peças independentes.** Corpo com contrato estável, roupas em guarda-roupa modular e movimentos em biblioteca, para crescer sem refazer.

## Cabelo: abordagem híbrida

Base de volume, mechas grandes modeladas, poucas *hair cards* nas bordas e detalhe assado em textura, com até 25 mil triângulos no LOD0 (a faixa inicial era de 6 a 10 mil, pensada para um modelo de 60 mil). Um auditor no papel de cabeleireiro define a ficha técnica do corte. Ver `HAIR.md`.

**Motivo:** as versões só com mechas geométricas ficaram com aspecto de escamas, capacete ou borda dura.

## Níveis de detalhe

| Versão | Triângulos | Uso |
|---|---|---|
| Master | ~1M | Imagens, closes e origem dos mapas; só local |
| LOD0 | até 150 mil | Animação e modelo principal |
| LOD1 | até 60 mil | Web |
| LOD2 | até 15 mil | Distância |

## Movimento: ferramentas adotadas na primeira versão

- **Retarget:** script próprio curto (`retarget.py`), porque o add-on avaliado falhou em modo headless.
- **Controles:** Rigify. **Exportação:** exportador glTF do Blender.
- **Fonte:** Quaternius UAL1 (CC0), baixado do espelho J-Ponzo (CC0) com sha256 fixado.
- **Em teste:** 100STYLE (captura real, CC BY 4.0, exige crédito) para o andar, porque na primeira versão as pernas ficaram em grande parte procedurais.
- **Esqueleto:** 63 ossos, provisório até o corpo ser congelado.

## Licença das roupas próprias

Ainda não escolhida. As fichas usam `LicenseRef-Avatar-Project` até o dono do projeto decidir; CC0 é difícil de desfazer depois de publicado.

## Roupas: decisões da segunda rodada

- **Dobras:** modeladas. O teste com Blender Cloth não gerou vincos úteis e foi descartado.
- **Segunda peça:** camiseta CC0 de Elvaerwyn (pacote shirts01 do MakeHuman), com pintura própria, para provar que o processo serve a peças de biblioteca.
- **Mangas longas:** ainda não suportadas, porque `wardrobe.py` zera os pesos do antebraço. É o próximo ajuste antes de moletons e camisas.

## Andar: captura real no lugar da versão procedural

O auditor comparou as duas no mesmo esqueleto: captura 7, procedural 5,5. A captura do 100STYLE (CC BY 4.0, crédito a Ian Mason obrigatório) foi mantida na velocidade própria, 0,94 m/s. A meta anterior de 1,2 m/s era nossa e foi retirada, porque esticar o ciclo o estragava. Não há mistura das duas versões.

## MetaHuman no lugar do corpo MPFB (27/12/2026)

- **Decisão:** a versão atual usa MetaHuman, porque o corpo e as roupas da versão MPFB continuavam estranhos. O teste
  exigia pálpebras, andar e digitação corretos no Blender, e passou. A versão MPFB fica como alternativa.
- **Fora do git:** nada do MetaHuman, nem o que deriva dele, é versionado enquanto o repositório for público.
- **Roupas:** camiseta da Microsoft Rocketbox (MIT) e jeans por molde costurado com FashionCraft (MIT), método previsto
  para as próximas peças. Substitui a modelagem à mão.
- **Cabelo:** cartões do MetaHuman guiados pelas mechas que já tínhamos; o cabelo pronto não chegava ao corte.
- **Expressões:** gravadas em arquivo de poses, porque o add-on MetaHuman for Blender zera chaves próprias a cada atualização.
- **Luz:** luz de retrato própria e transformação *Standard*; a do estúdio antigo estourava a pele.
- **Encerramento:** ajustes finos parados aqui. Ver limites e licenças em `METAHUMAN.md`.
