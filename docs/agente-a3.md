# Agente A3: a plataforma (T2)

A3 quer distribuir o lote pelas regras anunciadas sem bloquear quem compra de verdade, e não
sabe se quem pede é A1 ou A2. No fim de cada rodada, olha a telemetria, decide a política da
rodada seguinte e, quando há evidência forte, cancela vendas de um cluster coordenado. É um
agente Agno único que decide uma vez por rodada (D1, opção A); sem chave de API, a decisão vem
de uma política offline determinística (D3).

## Como usar (orquestração, #12)

```python
from ingresso_adversarial.a3.agente import AgenteA3
from ingresso_adversarial.modelos import criar_modelo
from ingresso_adversarial.simulacao import executar_abertura, montar_resultado

a3 = AgenteA3(criar_modelo())          # None sem chave: modo offline
politica = parametros.politica_inicial  # D5: limite 4, TTL 600, R1–R6 desligados

for numero in range(1, parametros.simulacao.rodadas + 1):
    abertura = executar_abertura(numero, politica, bot_a2, parametros, semente, log)
    resultado = montar_resultado(abertura, politica, estrategia)

    recomendacao = a3.analisar(abertura)              # Detector (só recomenda)
    moderacao = a3.moderar(abertura, recomendacao)    # cancela cluster confirmado
    # ... contestações: moderacao.contestar(cancelamento_id, justificativa)
    observacao = AgenteA3.completar_observacao(resultado.observacao_a3, recomendacao, moderacao)

    politica = a3.decidir(observacao, recomendacao, log)  # política da próxima rodada
```

`executar_rodada` não serve aqui: o Detector e a moderação precisam da `Abertura` (telemetria
e plataforma), e não só do `ResultadoRodada`.

O provedor sai do ambiente (`.env.example`): com `ANTHROPIC_API_KEY`, Claude
(`MODELO_ANTHROPIC`, padrão `claude-opus-5-5`); senão, com `GROQ_API_KEY`, Groq
(`MODELO_GROQ`, padrão `openai/gpt-oss-120b`); sem chave, modo offline. A fábrica
(`src/ingresso_adversarial/modelos.py`) é a mesma para A2.

## Arquivos (`src/ingresso_adversarial/a3/`)

| Arquivo | O que faz |
|---|---|
| `guardrails.py` | Confere a política proposta; fora dos limites, rejeita e mantém a vigente |
| `detector.py` | Marca contas e clusters de risco na telemetria e sugere controles (DA4) |
| `avaliacao.py` | Nota da rodada do ponto de vista de A3, só com a `ObservacaoA3` |
| `moderacao.py` | Cancelamento *a posteriori* de cluster confirmado e contestação (INV7) |
| `politica_offline.py` | Regras determinísticas: alternativa sem LLM e referência de comparação |
| `agente.py` | Agente Agno e o ciclo de fim de rodada |

## Guardrails

Toda proposta, do LLM ou da política offline, passa por `aprovar_politica`. Se algum
parâmetro sai dos limites, a proposta vira um evento `politica_rejeitada` com a lista de
problemas e a política vigente continua. Se passa, vira `decisao_a3` com a justificativa e a
origem (`llm` ou `offline`). Saída malformada do LLM (JSON inválido, `ttl=0`, texto livre)
também é rejeitada, sem derrubar a rodada.

| Parâmetro | Limite | Por quê |
|---|---|---|
| `ttl` | 120 a 1800 | Abaixo, A1 perde a reserva antes de pagar; acima, uma reserva prende o ingresso a abertura inteira |
| `limite_por_conta` | 1 a 4 | A3 pode apertar o limite anunciado, nunca afrouxar |
| Limite de requisições | ≥ 1 a cada 5 ticks | Não pode barrar a cadência de um A1 comum |
| R1, prazo da oferta | 30 a 600 | A1 precisa ver a oferta a tempo |
| R2 | por cluster ≥ por conta ≤ `limite_por_conta` | Coerência entre os limites |
| R3, custo | 0 a 50 | Acima disso vira barreira de preço |
| R4, prorrogação | 60 a 600 | |
| R5, limiar | ≥ 2 expirações | Uma expiração acontece com A1 honesto |
| Justificativa | não vazia | Toda decisão diz por quê |

Parâmetros de um controle desligado não são conferidos: não têm efeito no estoque.

## Detector

Lê a `Telemetria` (o lado interno da plataforma, com ids opacos) e devolve uma
`Recomendacao`. Não mexe no estoque.

| Nível | Regra |
|---|---|
| Conta marcada | ≥ 3 expirações e conversão ≤ 20% |
| Cluster marcado | ≥ 4 reservas e conversão ≤ 20% |
| Cluster confirmado | cluster marcado com ≥ 2 contas marcadas |

Só o cluster **confirmado** pode levar a cancelamento. Cada A1 é um cluster próprio, então um
comprador azarado com o prazo nunca chega à confirmação.

Os sinais também sugerem controles: periodicidade → R1, conversão baixa de cluster → R2,
expirações repetidas → R5, rejeições que revelam o limiar → R6.

**Falha (critério 5):** `detectar_com_seguranca` transforma qualquer erro do Detector em uma
recomendação vazia, marcada como indisponível, e registra `detector_indisponivel` no log. Sem
Detector, A3 não marca ninguém, não cancela nada e não muda a política offline; o estoque
segue com INV1–INV6.

Medido em 18 cenários (recaptura, intensivo e regular × sementes 1, 7 e 42 × TTL 120 e 600):
o cluster de recaptura é confirmado em todos, e nenhum cluster é confirmado quando todos
pagam. Com **TTL 120**, porém, 10 a 20 das 60 contas A1 são **marcadas**, porque o prazo curto
as faz perder reservas; com TTL 600, nenhuma. Marcar não pune, mas mostra o custo do TTL curto.

## Avaliação

A3 avalia a rodada só com a `ObservacaoA3`; os `Indicadores` (quem é A1 e quem é A2) ficam
para a análise. Cada componente vai de 0 a 1:

| Componente | Peso | Medida |
|---|---|---|
| Venda | 0,25 | parte do lote vendida |
| Justiça | 0,30 | parte do lote que não passou de 4 ingressos por cluster |
| Estoque livre | 0,25 | 1 − estoque retido médio |
| Atrito baixo | 0,20 | 1 − desistências ÷ contas que reservaram (indício do custo para A1) |

Cada controle ligado desconta 0,02 da nota: toda defesa tem custo, mesmo quando ele ainda não
aparece nos números. A justiça usa `vendidos_por_cluster`, que esta issue acrescentou à
`ObservacaoA3`.

## Moderação e contestação (INV7, critério 7)

`Moderacao.cancelar_cluster` só aceita cluster confirmado com o Detector disponível; qualquer
outro caso vira `cancelamento_rejeitado`. Cada venda cancelada guarda a evidência (os sinais do
Detector), a política em vigor e um evento `cancelamento`.

`Moderacao.contestar` aceita uma contestação por cancelamento:

- se o ingresso ainda está livre (no público ou ofertado à fila), a venda volta ao dono e o
  status vira `REVERTIDO`;
- se outra conta já reservou ou comprou, a venda dela vale e o status vira
  `PROCEDENTE_SEM_RESTAURACAO` (vale mesmo que essa reserva tenha expirado depois);
- se o dono está no limite por conta (INV3), nada muda, o evento `contestacao` registra o
  motivo `LIMITE_POR_CONTA` e a contestação não é gasta: ele pode tentar de novo.

Para restaurar, o núcleo ganhou `Plataforma.restaurar_venda`. O Estoque guarda o dono anterior
de cada venda cancelada, e só ele pode levar o ingresso de volta a `VENDIDO`, enquanto ninguém
o reservar de novo. O fluxo normal continua sem atalho para `VENDIDO` (DA2).

## Política offline

Parte da política vigente e só **liga ou aperta** controles: desligar quando o sinal some
convida A2 a voltar ao mesmo ataque.

| Gatilho | Resposta |
|---|---|
| Sinal do Detector | liga o controle sugerido |
| Justiça < 0,9 | `limite_por_conta` = 2 |
| Estoque livre < 0,6 | TTL 300 com R4 (não 120, pelo custo medido acima) |
| Detector indisponível | mantém a política |

Contra várias contas que compram rápido e pagam, limitar requisições não tira ingresso (cada
conta ainda chega ao limite) e R2 não pega quem não segura reserva. Medido: o bot intensivo
continuou com 40 ingressos. O que reduz a fatia do cluster é o limite por conta.

Três rodadas encadeadas (semente 42):

| Ataque | Nota da rodada 1 | Nota da rodada 3 | O que mudou |
|---|---|---|---|
| Recaptura | 0,712 | 0,746 | estoque livre 0,46 → 0,82 |
| Intensivo | 0,826 | 0,830 | justiça 0,64 → 0,82, venda 1,00 → 0,91 |
| Regular | 0,857 | 0,817 | liga R1 e R6 sem necessidade e paga o custo |

## Agente Agno

- **Instruções:** objetivo de A3, custo do falso positivo, efeito de cada controle e os
  limites dos guardrails.
- **Tool `ler_indicadores`:** entrega a observação, a política vigente, a avaliação, a
  recomendação do Detector e, em `rodadas_anteriores`, a nota e os controles de cada rodada
  guardada na memória. A conversão e as vendas por conta e por cluster ficam de fora: crescem
  com a população, e o Detector já as resume nos sinais e nas contas marcadas.
- **Saída:** `output_schema=PoliticaA3`. Com saída estruturada nativa (Claude), o modelo a usa
  junto com a tool. O Groq não aceita o "modo JSON" do Agno junto com tools (erro 400 visto com
  a chave real no PR #18); sem saída nativa, o modelo decide com a tool e responde em texto, e
  um `parser_model` (o mesmo modelo, chamado sem tools) converte a resposta na `PoliticaA3`.
- **Memória:** sessão em `InMemoryDb`, com as últimas 5 rodadas no contexto, para o agente
  comparar a nota com a das rodadas anteriores e perceber se a mudança ajudou. Das rodadas
  anteriores voltam só o pedido e a resposta de A3; os resultados antigos da tool saem do
  histórico (`max_tool_calls_from_history=0`). Com eles, a requisição de A3 passava do limite
  de 8000 tokens por minuto do plano gratuito do Groq a partir da rodada 4 (#21).

O Agno não levanta a falha do modelo (rede, cota): devolve `RunStatus.error` com a mensagem no
conteúdo. O agente confere o status, registra `a3_modelo_falhou` e decide pela política
offline.

O teste de fumaça usa `tests/modelo_falso.py`, um modelo Agno que segue um roteiro (chamar a
tool, responder um JSON, falhar). Serve também para testar A2. Para o caso do Groq,
`test_a3_agente.py` usa uma variante que recusa `response_format` junto com tools, com o mesmo
erro 400 do provedor.

## Critérios de aceite da #11

| Critério | Teste |
|---|---|
| 5: Detector em falha não viola INV1–INV6 | `test_a3_detector.py::test_criterio_5_detector_em_falha_nao_viola_inv1_a_inv6` |
| 7: cancelamento com evidência, revertido por contestação | `test_a3_moderacao.py::test_criterio_7_contestacao_reverte_o_cancelamento` |
| Política inválida rejeitada e registrada | `test_a3_guardrails.py`, `test_a3_agente.py` |
| Toda decisão registra a justificativa | `test_a3_guardrails.py`, `test_a3_politica_offline.py` |
| Fumaça do agente com modelo falso | `test_a3_agente.py::test_fumaca_o_agente_le_os_indicadores_e_devolve_a_politica` |
| Decide pelo LLM com e sem saída estruturada nativa (Groq e Claude) | `test_a3_agente.py::test_saida_estruturada_com_e_sem_suporte_nativo` |

## Mudanças fora de `a3/`

- `simulacao/telemetria.py`: `cluster_da_conta`, para o Detector agrupar contas.
- `contratos.py` e `simulacao/observacoes.py`: `ObservacaoA3.vendidos_por_cluster`.
- `estoque.py` e `plataforma.py`: restauração de venda contestada.

## Limitações

- A venda cancelada não é reembolsada: a cobrança continua registrada (INV6 consistente),
  mas um sistema real devolveria o valor.
- Ninguém contesta sozinho na simulação; cabe à orquestração decidir quem contesta (por
  exemplo, todo A1 com venda cancelada).
- `Indicadores.contestacoes` continua 0; o número de contestações sai de
  `Moderacao.contestacoes()` e entra na `ObservacaoA3`.
- A população A1 não informa origem nas requisições. Com o limite de requisições **por
  origem**, todos os A1 dividem um único limite; por isso A3 usa o limite por conta.
- A política offline nunca relaxa, então paga por controles inúteis quando a ameaça some.
- Os pesos da avaliação e os limiares do Detector são ilustrativos, como os parâmetros do T1.
