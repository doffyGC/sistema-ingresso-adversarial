# Análise dos resultados (#13)

Esta seção lê o log das execuções do protótipo (#12) e responde à pergunta central do
trabalho: **como as decisões de um agente influenciam o comportamento do adversário nas
rodadas seguintes?** Toda afirmação abaixo cita a rodada e a decisão do log que a sustenta.

## Como gerar o relatório

O relatório sai por comando a partir de qualquer log no formato do contrato (#8):

```bash
uv run python -m ingresso_adversarial                                         # grava logs/execucao-s42-offline.jsonl
uv run python -m ingresso_adversarial.relatorio logs/execucao-s42-offline.jsonl
```

O segundo comando grava `relatorios/execucao-s42-offline/relatorio.md` e os gráficos em
`graficos/` ao lado. O relatório traz os indicadores por rodada, a tabela no formato da
síntese da 3.3, a classificação de cada rodada na matriz da 3.2, os números da
imobilização de estoque e a justificativa de cada decisão de A2 e A3. Os módulos ficam em
`src/ingresso_adversarial/relatorio/`.

## Execuções analisadas

| Execução | Modo | Semente | Rodadas | Eventos | Papel na análise |
|---|---|-:|-:|-:|---|
| `execucao-s42-offline` | offline | 42 | 5 | 36 444 | Referência: todas as tabelas e gráficos abaixo |
| `execucao-s7-offline` | offline | 7 | 5 | 36 242 | Robustez: a trajetória se repete? |
| `execucao-s2026-offline` | offline | 2026 | 5 | 44 029 | Robustez: a trajetória se repete? |

As três execuções usam os parâmetros de `config/parametros.toml`: lote de 100 ingressos
(20 premium), 60 compradores A1 e até 10 contas para A2. O modo LLM fica fora desta
análise; o motivo está em [Limitações](#limitações).

## O que aconteceu, rodada a rodada

Execução de referência (semente 42). A célula é a da matriz da 3.2
([`modelo-estatico.md`](modelo-estatico.md)): A2 Regular (R) ou Intensivo (I), A3 Permitir
(P) ou Controlar (C).

| Rodada | A2 | A3 (política em vigor) | Célula | Ingressos A1 (premium) | Ingressos A2 (premium) | Ganho de A2 | Desistências A1 |
|-:|---|---|:-:|-:|-:|-:|-:|
| 1 | Intensivo: 5 contas, 600 req/min | Inicial: 4 por conta, TTL 10 min, nenhum controle | (I, P) | 71 (1) | 20 (19) | 13 280 | 8 |
| 2 | Intensivo: 5 contas, 600 req/min | R1 e limite de **2** por conta | (I, C) | 71 (8) | 10 (10) | 6 920 | 5 |
| 3 | Pulverizar contas: **10** contas, 240 req/min | R1, R2, R5 e R6 | (I, C) | 71 (1) | 20 (18) | 12 520 | 7 |
| 4 | Pulverizar contas: 10 contas, 120 req/min | R1, R2, R5 e R6 | (I, C) | 71 (3) | 20 (16) | 11 240 | 7 |
| 5 | Comprar: 10 contas, 60 req/min | R1, R2, R5 e R6 | (R, C) | 71 (7) | 20 (10) | 7 400 | 4 |

![Ingressos comprados: A1 × A2](../diagramas/relatorio/ingressos.png)

![Conversão reserva → pagamento: A1 × A2](../diagramas/relatorio/conversao.png)

![Estoque retido médio](../diagramas/relatorio/estoque_retido.png)

![Desistências de A1](../diagramas/relatorio/desistencia_a1.png)

![Falsos positivos sobre A1](../diagramas/relatorio/falsos_positivos_a1.png)

**A trajetória se repete nas três sementes.** Nas sementes 7 e 2026, as células são as
mesmas — (I, P) → (I, C) → (I, C) → (I, C) → (R, C) —, A2 passa de 5 para 10 contas na
rodada 3 e termina em Comprar, e o ganho de A2 cai de 13 280 a 13 920 na rodada 1 para
7 400 na rodada 5. O que muda entre as sementes é a população A1 (73 a 80 ingressos por
rodada) e, na semente 7, A3 não liga o R1.

## Resposta à pergunta central

**As decisões de um agente influenciam o adversário pelo que elas deixam o adversário
observar.** O log mostra quatro passagens em que a decisão de um lado muda a do outro na
rodada seguinte.

**1. A3 reage à concentração da rodada 1 (rodada 1 → 2).** Na rodada 1, A2 comprou 19 dos
20 ingressos premium. A3 justifica a política da rodada 2 com *"venda concentrada (justiça
0.82) -> limite por conta 2"* e *"devoluções em ciclo (recaptura) -> liga r1"*
(`decisao_a3`, rodada 2). Efeito na rodada 2: com 5 contas e 2 ingressos por conta, A2 cai
de 20 para 10 ingressos, e A1 passa de 1 para 8 premium. O ganho de A2 cai quase pela
metade (13 280 → 6 920).

**2. A2 aprende o limiar e multiplica identidades (rodada 2 → 3).** Na rodada 2, a Borda
ainda respondia com a categoria específica: A2 viu `LIMITE_INGRESSOS` e o limiar exposto
*"2 por conta"* (coluna "observável" do relatório). A2 justifica a rodada 3 com *"O
resultado piorou, então troca para PULVERIZAR_CONTAS"* (`decisao_a2`, rodada 3) e dobra as
contas, de 5 para 10. Com isso, volta aos 20 ingressos (18 premium) e recupera o ganho
(12 520). É a "terceira saída" que a 3.3 descreve e a matriz 2×2 não representa: A2
**mantém o objetivo e muda a ação**, contornando o limite por identidade com mais
identidades (P1).

**3. A3 passa a competir em informação (rodada 2 → 3 → 4).** Na mesma passagem, A3 liga
R2, R5 e **R6** com a justificativa *"rejeições que revelam o limiar -> liga r6"*
(`decisao_a3`, rodada 3). Na rodada 3, A2 recebe 100 respostas `REJEITADA`, sem motivo, no
lugar das categorias específicas. A2 justifica a rodada 4 com *"recebeu recusas sem motivo
(mensagem genérica). Ajustes: ritmo pela metade e uma origem por conta, porque a recusa
não diz o motivo"* (`decisao_a2`, rodada 4), e repete o ajuste na rodada 5 (240 → 120 → 60
req/min). Sem saber qual regra o barrou, A2 passa a se ajustar às cegas. É a virada da
rodada 3 do modelo dinâmico ([`modelo-dinamico.md`](modelo-dinamico.md)) acontecendo na
simulação: a mensagem genérica não endurece nenhuma regra, mas degrada o canal de
aprendizado de A2.

**4. A2 desiste de escalar quando a margem cai (rodada 4 → 5).** O ganho de A2 cai de
12 520 para 11 240 porque a fatia premium de A2 cai (18 → 16). A2 justifica a rodada 5 com
*"O resultado piorou, então troca para COMPRAR"* (`decisao_a2`, rodada 5). Comprando de
verdade com as 10 contas, A2 fica com 10 premium e 10 pista e ganha 7 400 — o valor bate
com a economia de `config/parametros.toml`: 10 × (1 200 − 500) + 10 × (260 − 200) − 10 ×
15 (contas) − 10 × 5 (origens) = 7 400.

**O que não aconteceu:** A3 nunca relaxou. Em nenhuma das três sementes A3 desligou um
controle; da rodada 3 em diante, a justificativa é *"mantém a política: nenhum sinal
novo"* (`decisao_a3`, rodadas 4 e 5). Mesmo com A2 em Regular na rodada 5, A3 continua em
Controlar.

## Comparação com o modelo estático (3.2)

| Rodada | Célula | Payoff (A2, A3) | A2: previsto → feito | A3: previsto → feito |
|-:|:-:|:-:|---|---|
| 1 | (I, P) | (4, 0) | Intensivo → Intensivo ✔ | Controlar → Controlar ✔ |
| 2 | (I, C) | (1, 2) | Regular → Intensivo ✘ | Controlar → Controlar ✔ |
| 3 | (I, C) | (1, 2) | Regular → Intensivo ✘ | Controlar → Controlar ✔ |
| 4 | (I, C) | (1, 2) | Regular → Regular ✔ | Controlar → Controlar ✔ |
| 5 | (R, C) | (2, 1) | — | — |

**A3 seguiu a melhor resposta prevista em 4 de 4 adaptações; A2, em 2 de 4.** A rodada 1
caiu exatamente no estado inicial da 3.3, (I, P) = (4, 0), o pior resultado para A3, que
é quem tem incentivo para mudar — e mudou.

**Onde a matriz acerta e onde falha.** O modelo estático prevê que, contra Controlar, A2
prefere Regular, porque (R, C) = 2 > (I, C) = 1. O log confirma a ordem **para a mesma
ação**: Intensivo com 5 contas contra o limite rendeu 6 920 (rodada 2), menos que Comprar
contra os mesmos controles, 7 400 (rodada 5). Mas A2 não recuou na rodada 3: trocou de
forma dentro de Intensivo e, pulverizando contas, rendeu 12 520 — mais que Regular. A
ordem observada dos ganhos de A2 é:

```text
(I, P) 13 280  >  (I, C) pulverizando 12 520 / 11 240  >  (R, C) 7 400  >  (I, C) intensivo 6 920
```

A matriz trata "Intensivo" como uma ação fixa; na simulação, como a 3.3 previu, o
repertório de A2 cresce, e uma nova forma de Intensivo adia o recuo por duas rodadas.

**O ciclo das melhores respostas ficou pela metade.** A 3.2 não tem equilíbrio em
estratégias puras, e o ciclo previsto é (I, P) → (I, C) → (R, C) → (R, P) → (I, P). O log
percorre (I, P) → (I, C) → (R, C) e para: a melhor resposta de A3 contra Regular seria
Permitir (3 > 1), mas A3 não relaxa. Nas cinco rodadas, o sistema não volta a (R, P) e,
portanto, não reabre a escalada de A2.

**A pergunta da decisão D4 — A2 converge para comprar de verdade ou migra para a disputa
por identidades (P1)?** As duas coisas, nessa ordem. Primeiro A2 migra para a disputa por
identidades (5 → 10 contas na rodada 3, o máximo que os parâmetros permitem); depois,
quando a margem dessas identidades cai, passa a comprar de verdade com elas (rodada 5). O
T1 previa a migração para P1; o que o log acrescenta é que, com o limite de contas, a
migração esgota e o comportamento final é compra dentro do limite por identidade.

## Imobilização de estoque e o risco 9 → 4

A ameaça prioritária do T1 é a imobilização de estoque (cenário T1 de
[`riscos.md`](riscos.md), risco 9), e a resposta de [`resiliencia.md`](resiliencia.md) o
levaria a 4. **Este log não mede essa queda**, por um motivo que ele mesmo mostra: A2 não
escolheu `IMOBILIZACAO_RECAPTURA` em nenhuma rodada das três sementes. Em todas, A2 teve 0
reservas expiradas, 0 recapturas e 100% de conversão: pagou tudo o que reservou.

O estoque retido que aparece (16% a 20% do lote, em média, em todas as rodadas) vem de
A1: parte dos compradores legítimos demora mais que o TTL para pagar (o prazo de pagamento
vai até 900 s, e o TTL é 600 s), e a conversão de A1 fica perto de 80%.

O log mostra também um **falso alarme do detector**. A3 ligou o R1 na rodada 2 por
*"devoluções em ciclo (recaptura)"*, a partir da periodicidade de 821 s vista na rodada 1.
Mas A2 não fez nenhuma recaptura: o ciclo vinha das reservas de A1 que expiravam. É a
assimetria da 3.3 — A3 observa comportamento, não identidade. Neste caso o alarme não
custou nada a A1, porque o R1 só manda o ingresso expirado para a fila.

O que o log permite afirmar sobre a resposta: os controles R1, R2 e R5, que fazem parte
dela, ficaram ligados da rodada 3 em diante sem produzir nenhum falso positivo.

## Custo para A1

- **Nenhuma conta de A1 foi cancelada** em nenhuma rodada das três sementes (0 falsos
  positivos), embora A3 tenha marcado de 4 a 10 contas por rodada a partir da rodada 2.
- **A conversão de A1 fica estável** (79% a 83% na semente 42), com ou sem controles.
- **A quantidade de ingressos de A1 não muda** (71 em todas as rodadas da semente 42). Com
  estes parâmetros, o lote nunca esgota: de 81 a 99 dos 100 ingressos são vendidos. A
  escassez está no setor premium (20 lugares), e é ali que os controles fazem diferença:
  A1 passa de 1 para 7 premium na semente 42, de 1 para 10 na semente 7 e de 0 para 10 na
  semente 2026.
- **As desistências não têm tendência comum:** caem na semente 42 (8 → 4), oscilam na
  semente 7 (8 → 6) e sobem na semente 2026 (9 → 12).

Na comparação com o T1, o custo para A1 previsto na 3.3 (falsos positivos e atrito que se
acumulam) não aparece nestas execuções. Os controles que A3 escolheu (limite por conta, R1,
R2, R5 e R6) são justamente os que [`resiliencia.md`](resiliencia.md) desenhou para não
acrescentar nenhum passo a quem reserva e paga em tempo.

## Limitações

- **Só o modo offline foi analisado.** No modo offline, A2 e A3 decidem por políticas
  determinísticas, e as justificativas citadas acima são saídas dessas regras, não o
  raciocínio de um LLM. A decisão D1 (a justificativa do LLM como evidência) não foi
  exercitada. O modo LLM ficou de fora por dois motivos registrados em
  [`orquestracao.md`](orquestracao.md): com o Groq, A3 cai sempre na política offline (a
  correção está na branch `dev-lorenzo`, ainda fora da `main`), e a chave da Anthropic não
  foi testada. No modo LLM, a mesma semente também não reproduz o mesmo log.
- **A ameaça prioritária não foi exercitada.** A política offline de A2 nunca escolhe
  `IMOBILIZACAO_RECAPTURA`, então a queda de risco 9 → 4 da imobilização não pode ser medida
  com estes logs.
- **A população A1 é a mesma em todas as rodadas.** A orquestração usa a mesma semente em
  todas as rodadas (#12), de propósito: a diferença entre rodadas vem só das decisões. A
  robustez foi verificada com apenas três sementes.
- **Os parâmetros são ilustrativos e moldam o resultado.** O lote de 100 ingressos nunca
  esgota, então não há escassez total, só no setor premium. O teto de 10 contas para A2
  (`contas_a2_max`) é atingido já na rodada 3: a disputa por identidades para ali por
  limite do parâmetro, não por decisão de A2.
- **Cinco rodadas não bastam para ver o ciclo completo.** A3 não relaxou nenhum controle no
  período, e a política offline de A3 só liga controles. Não dá para dizer se o sistema
  voltaria a (R, P) e reabriria a escalada.
- **O mapeamento para a matriz 2×2 é uma simplificação.** Cinco tipos de estratégia de A2
  contam como Intensivo, e qualquer controle ligado conta como Controlar. A análise acima
  mostra que é justamente dentro de "Intensivo" que A2 se adapta.
- **Ninguém contesta um cancelamento.** A contestação existe na moderação de A3, mas a
  simulação não sorteia quem contesta (limitação registrada em
  [`orquestracao.md`](orquestracao.md)), e nenhuma conta foi cancelada nestas execuções.

## Melhorias

1. **Rodar e analisar o modo LLM** depois que a correção de A3 com o Groq entrar na `main`,
   comparando, na mesma semente, as decisões e justificativas do LLM com as da política
   offline.
2. **Exercitar a imobilização:** permitir fixar a estratégia de A2 numa rodada (por exemplo,
   `IMOBILIZACAO_RECAPTURA`) e medir recapturas, estoque retido e ganho de A2 com e sem R1,
   R2, R3 e R5. Esses números dariam a evidência do risco 9 → 4.
3. **Dar a A3 a opção de relaxar:** uma política offline que desliga controles quando os
   sinais somem permitiria observar o ciclo completo da 3.2.
4. **Criar escassez total:** rodar com lote menor ou mais compradores A1, para que os
   controles disputem a quantidade, e não só o setor premium.
5. **Relatório de várias execuções:** juntar vários logs (sementes diferentes) num só
   relatório, com média e dispersão de cada indicador por rodada.
