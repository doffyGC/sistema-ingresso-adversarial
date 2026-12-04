# Orquestração das rodadas, execução e evidências (#12)

É o ciclo adaptativo da seção 3.3 ([`modelo-dinamico.md`](modelo-dinamico.md)) rodando:
**ação → resposta → observação → adaptação**, por N rodadas, com tudo registrado num log
que permite reconstruir a evolução. Junta os módulos do grupo: núcleo e contratos (#8),
simulação da abertura (#9), agente A2 (#10) e agente A3 (#11).

## Como executar

Pré-requisito: [uv](https://docs.astral.sh/uv/) instalado. Na raiz do repositório:

```bash
uv sync                                                   # instala as dependências
uv run python -m ingresso_adversarial                     # 5 rodadas, semente 42, offline
uv run python -m ingresso_adversarial --rodadas 3 --semente 7 --saida logs/teste.jsonl
uv run pytest                                             # testes
```

| Argumento | Padrão | O que faz |
|---|---|---|
| `--rodadas` | `5` (D4; mínimo exigido: 3) | Quantas aberturas de vendas |
| `--semente` | `42` | Semente de toda a execução |
| `--modo` | `offline` | `offline`: políticas determinísticas, sem chave; `llm`: A2 e A3 decidem com o modelo |
| `--saida` | `logs/execucao-s<semente>-<modo>.jsonl` | Arquivo do log |

Os padrões de rodadas e semente vêm de [`config/parametros.toml`](../config/parametros.toml),
assim como o lote, a população A1 e a economia de A2.

### Modo LLM

Copie `.env.example` para `.env` e preencha **uma** chave. O código não lê o `.env` sozinho:
passe-o ao `uv`.

```bash
uv run --env-file .env python -m ingresso_adversarial --modo llm
```

- Com `ANTHROPIC_API_KEY`: Claude (`MODELO_ANTHROPIC`, padrão `claude-opus-5-5`).
- Senão, com `GROQ_API_KEY`: Groq (`MODELO_GROQ`, padrão `openai/gpt-oss-120b`).
- Sem chave, `--modo llm` para com erro, em vez de rodar offline sem avisar.

Chave vazia conta como ausente, e o `--env-file` não sobrescreve uma variável já exportada
no shell (detalhes em [`agente-a2.md`](agente-a2.md)).

No limite de requisições do provedor (429) ou numa queda do servidor, o modelo espera e
tenta de novo: 2, 4, 8 e 16 s, usando as novas tentativas do próprio Agno
(`modelos.com_novas_tentativas`). Se ainda falhar, o agente decide naquela rodada pela
política offline, registra a falha no log e a execução continua.

## Arquitetura dos agentes

![Ciclo das rodadas no Trabalho 2](../diagramas/orquestracao-t2.png)

Fonte editável em [`diagramas/orquestracao-t2.mmd`](../diagramas/orquestracao-t2.mmd)
(Mermaid). Os componentes internos da plataforma estão em
[`diagramas/arquitetura-t2.png`](../diagramas/arquitetura-t2.png).

Cada rodada (`orquestracao.executar`, em `src/ingresso_adversarial/orquestracao.py`):

1. **Decisões simultâneas.** No início da rodada, A3 escolhe a `PoliticaA3` e A2 escolhe a
   `EstrategiaA2`. Nenhum vê a escolha do outro: cada um conhece só o resultado das rodadas
   anteriores. Na rodada 1, A3 não decide: vale a política inicial (D5).
2. **Abertura de vendas.** A população A1 e o bot de A2 agem tick a tick pela Borda, com a
   política escolhida (`simulacao.executar_abertura`).
3. **Análise e moderação de A3.** O Detector lê a telemetria e recomenda; a moderação
   cancela as vendas de cluster confirmado.
4. **Observações.** Depois da moderação, para os cancelamentos chegarem a A2:
   `ObservacaoA2` (só as respostas da Borda ao bot) vai para A2, e `ObservacaoA3`
   (telemetria com ids opacos) fica guardada para A3 decidir no início da próxima rodada.
   Os `Indicadores` (quem é A1 e quem é A2) vão só para o log, nunca para os agentes.

| Agente | Decide com | Guardrail | Sem modelo ou com falha |
|---|---|---|---|
| **A1** | — (população simulada, D1) | — | — |
| **A2** | Agno, tools `ler_observacao` e `ler_historico`, memória das rodadas | Repertório e limiar já visto ([`agente-a2.md`](agente-a2.md)) | Política offline de A2 |
| **A3** | Agno, tool `ler_indicadores`, memória das últimas 5 rodadas | Limites da plataforma ([`agente-a3.md`](agente-a3.md)) | Política offline de A3 |

**Semente.** A mesma semente vale para todas as rodadas. A população A1 se repete, e a
diferença entre uma rodada e outra vem só das decisões de A2 e A3.

## Como ler as evidências

O log é um JSONL: cada linha é um `Evento` (`contratos.py`) com `seq`, `rodada`, `tick`,
`tipo`, `quem` e `dados`. Não há hora real no log: **em modo offline, a mesma semente gera o
mesmo arquivo**, byte a byte.

| Tipo | Quando | O que olhar em `dados` |
|---|---|---|
| `execucao` | Primeira linha | `modo`, `modelos` (provedor:id de A2 e A3), `semente`, `rodadas`, `parametros` |
| `decisao_a3` | Início das rodadas 2 em diante | `origem` (`llm` ou `offline`), `politica`, `ligados`, `justificativa` |
| `decisao_a2` | Início de cada rodada | `fonte`, `substituiu` (guardrail ou falha do modelo), `estrategia`, `justificativa` |
| `politica` | Abertura da rodada | Política em vigor e controles ligados |
| `requisicao`, `reserva`, `pagamento`, `expiracao`... | Durante a abertura | Ações e respostas, tick a tick ([`nucleo-ambiente.md`](nucleo-ambiente.md)) |
| `cancelamento`, `detector_indisponivel` | Fim da abertura | Moderação de A3 |
| `resultado_rodada` | Última linha da rodada | `indicadores`, `observacao_a2`, `observacao_a3`, `politica`, `estrategia` |
| `falha_modelo_a2`, `a3_modelo_falhou` | Quando o modelo falha | Erro; a decisão da rodada veio da política offline |
| `estrategia_rejeitada_a2`, `politica_rejeitada` | Quando o guardrail barra | Proposta e violações |

O terminal mostra um resumo por rodada. Para a evolução completa, filtre o log:

```python
import json

for linha in open("logs/execucao-s42-offline.jsonl", encoding="utf-8"):
    evento = json.loads(linha)
    if evento["tipo"] in ("decisao_a2", "decisao_a3"):
        print(evento["rodada"], evento["quem"], evento["dados"]["justificativa"])
    elif evento["tipo"] == "resultado_rodada":
        print(evento["rodada"], evento["dados"]["indicadores"])
```

Execução de referência (`--rodadas 5 --semente 42 --modo offline`, 36 444 eventos):

| Rodada | Ingressos A1 | Ingressos A2 | Ganho de A2 | Controles de A3 |
|-:|-:|-:|-:|---|
| 1 | 71 | 20 | 13 280 | nenhum |
| 2 | 71 | 10 | 6 920 | r1 |
| 3 | 71 | 20 | 12 520 | r1, r2, r5, r6 |
| 4 | 71 | 20 | 11 240 | r1, r2, r5, r6 |
| 5 | 71 | 20 | 7 400 | r1, r2, r5, r6 |

A análise dessas evidências é o relatório da #13.

## Critérios de aceite da #12

| Critério | Como foi verificado |
|---|---|
| Execução completa em modo offline, sem chave | `tests/test_cli.py::test_criterio_execucao_offline_completa_sem_chave` e a execução de referência acima |
| Execução completa em modo LLM com chave do Groq | Executada com chave real (`--rodadas 5 --semente 42 --modo llm`, `openai/gpt-oss-120b`): as 5 rodadas terminam, A2 decide pelo LLM em todas e A3 decide pelo LLM nas rodadas 2 a 5, sem nenhuma falha do modelo no log (depois do #19, do #22 e da correção da #23; ver Limitações). Nos testes, o modelo falso (`test_orquestracao.py`) |
| Offline: mesma semente → mesmo log | `tests/test_orquestracao.py::test_criterio_offline_mesma_semente_mesmo_log` e duas execuções da CLI comparadas com `cmp` |
| Alguém de fora do grupo roda seguindo só o README | Seção "Trabalho 2 — protótipo" do README |

## Limitações

- Ninguém contesta um cancelamento na simulação: a contestação existe na moderação
  (`Moderacao.contestar`), mas a orquestração não sorteia quem contesta.
- **Com o Groq, o contexto dos agentes precisa caber no plano gratuito.** O erro 400 de
  saída estruturada junto com tools foi corrigido no #19 com um `parser_model`
  ([`agente-a3.md`](agente-a3.md)). Depois, A3 (#21) e A2 (#23) passavam do limite de
  8000 tokens por minuto (`413`) nas últimas rodadas, porque o histórico reenviava as
  leituras de todas as rodadas anteriores. Os dois agentes agora só reenviam as decisões
  ([`agente-a2.md`](agente-a2.md), [`agente-a3.md`](agente-a3.md)), e a execução de 5 rodadas
  não teve falha do modelo. Com mais rodadas, o contexto ainda cresce, e o limite pode voltar
  (não testado).
- No modo LLM, a mesma semente não garante o mesmo log: a resposta do modelo varia.
- Com a mesma semente em todas as rodadas, a população A1 não muda. Variar a população é
  rodar com outra `--semente`.
