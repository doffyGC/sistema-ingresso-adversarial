# Agente A2: o comprador adversarial (T2)

A2 quer o máximo de ingressos de alto valor ao menor custo e risco. Ele não conhece as regras
da plataforma: infere a partir das respostas da Borda. A cada rodada, escolhe uma estratégia
olhando o que deu certo e o que deu errado antes. A adaptação sai do que A2 observou, nunca de
uma lista fixa de estratégias executada em ordem.

Seguindo o D1 (opção A), o trabalho é dividido em duas partes:

- **a decisão**, uma vez por rodada: o agente Agno (com LLM) ou a política offline escolhe a
  `EstrategiaA2`;
- **a execução**, tick a tick: o `BotA2`, determinístico, transforma a estratégia em
  requisições, sempre pela Borda.

## Como usar

```python
from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a2 import AgenteA2, BotA2
from ingresso_adversarial.eventos import Log
from ingresso_adversarial.modelos import criar_modelo
from ingresso_adversarial.simulacao import executar_abertura, montar_resultado

parametros = carregar_parametros()
log = Log()
a2 = AgenteA2(parametros, modelo=criar_modelo(), log=log)  # modelo None = modo offline

for numero in range(1, parametros.simulacao.rodadas + 1):
    estrategia = a2.decidir(numero)                          # uma decisão por rodada
    abertura = executar_abertura(numero, politica, BotA2(estrategia), parametros, 42, log)
    # ... a moderação de A3 (#11) entra aqui, antes de montar o resultado
    resultado = montar_resultado(abertura, politica, estrategia)
    a2.observar(resultado.observacao_a2)                     # A2 só vê a ObservacaoA2
```

A `politica` de cada rodada vem de A3 (#11), e o laço completo é da orquestração (#12). Se não
houver moderação, `executar_rodada` faz as duas etapas de uma vez.

## Arquivos (`src/ingresso_adversarial/a2/`)

| Arquivo | O que faz |
|---|---|
| `repertorio.py` | As sete estratégias, ligadas aos pontos de exploração do T1. Cada entrada traz as próprias regras de coerência e os parâmetros com que a política offline começa |
| `limiar.py` | `LimiarVisto`: o limite de requisições que um 429 revelou, e o ritmo de uma estratégia no critério dele |
| `bot.py` | `BotA2`: executa a estratégia tick a tick, no formato `Participante` da rodada (#9) |
| `avaliacao.py` | O ganho da rodada do ponto de vista de A2, só a partir da `ObservacaoA2` |
| `guardrail.py` | Rejeita saída fora do schema, tipo fora do repertório e parâmetros inválidos |
| `politica_offline.py` | Decide sem LLM, de forma determinística, a partir do que A2 observou |
| `agente.py` | `AgenteA2`: agente Agno com tools, saída estruturada e memória; registra cada `DecisaoA2` no log |

### Provedor (D3)

A escolha do provedor é `criar_modelo()`, em `src/ingresso_adversarial/modelos.py`, a mesma
do agente de A3 (#11). Pela D3, é Anthropic (`claude-opus-5-5`) se houver `ANTHROPIC_API_KEY`,
senão Groq (`openai/gpt-oss-120b`) se houver `GROQ_API_KEY`, senão nenhum (modo offline). As
chaves vêm do ambiente: `criar_modelo()` só lê `os.environ`, e nada carrega o `.env` sozinho.
Para usar o `.env` (copiado do `.env.example`), passe-o ao `uv`:

```bash
uv run --env-file .env python seu_script.py
```

Sem o `--env-file` (ou as variáveis exportadas no shell), as chaves não chegam e o agente fica
em modo offline. Para usar o Groq tendo também uma chave da Anthropic (sem crédito, por
exemplo), deixe `ANTHROPIC_API_KEY` vazia no `.env`: chave vazia conta como ausente. O
`--env-file` não sobrescreve o que já está no shell; se `ANTHROPIC_API_KEY` estiver exportada
lá, remova-a antes (`unset ANTHROPIC_API_KEY`).

## Repertório

| Estratégia | Pontos de exploração | De onde vem no T1 | O que o bot faz |
|---|---|---|---|
| `REGULAR` | nenhum (linha de base) | Célula Regular do jogo estático (3.2) | Uma ou duas contas, cadência humana, paga o que reserva |
| `INTENSIVO` | PE1, PE2, PE5 | Célula Intensivo (3.2), rodada 1 do 3.3 | Poucas contas e muitas requisições, premium primeiro, paga na hora |
| `IMOBILIZACAO_RECAPTURA` | PE2, PE3, PE1 | Rodada 3 do 3.3, ameaça prioritária T1 | Reserva sem pagar, sabe quando cada reserva expira e reserva o mesmo ingresso de novo nesse instante. Inicia o pagamento para ganhar a prorrogação do R4, se existir. Paga só uma fração, perto do fim do prazo |
| `PULVERIZAR_CONTAS` | PE4, PE6, PE7 | Rodada 2 do 3.3, cadeia de calibragem | Muitas contas, clusters e origens, cada uma abaixo do limiar descoberto, uma reserva ativa por conta |
| `PAGAR_FRACAO` | PE2, PE4 | Resposta à conversão por cluster que A3 passa a medir | Reserva em volume e paga uma parte, para a conversão parecer a de um comprador comum |
| `OCUPAR_FILA` | PE8, PE4 | Adaptação para a rodada 3 do 3.3, escala por identidades | Coloca todas as contas na fila (cada conta é um bilhete) e aceita as ofertas |
| `COMPRAR` | PE4 | Condição de estabilização do 3.3 | Compra de verdade com todas as contas, uma reserva por vez |

O `REGULAR` é a única estratégia sem ponto de exploração, e de propósito: é a linha de base com
que A2 mede quanto a exploração rende a mais.

O guardrail confere a coerência entre o tipo e os parâmetros. As regras ficam na entrada de
cada tipo no `REPERTORIO`, e o mesmo texto vai para as instruções do agente. Por exemplo:

- `PAGAR_FRACAO` com `fracao_pagamento = 1` não é a estratégia que diz ser e é rejeitada;
- `INTENSIVO` usa no máximo metade de `contas_a2_max` (poucas contas);
- `COMPRAR` paga tudo e compra pela lista: não entra na fila nem monitora a disponibilidade.

Duas regras valem para todos os tipos:

- os limites de infraestrutura: até `contas_a2_max` contas (D4), `origens_max` origens e
  `requisicoes_por_minuto_max`, em `[a2]` de `config/parametros.toml`;
- o limiar que um 429 já revelou a A2, se revelou. Acima dele, as requisições só levam 429. O
  critério é o ritmo por origem, ou por conta, conforme o limiar (`LimiarVisto`).

O guardrail vale para as duas fontes de decisão: a saída do LLM e a estratégia da política
offline passam pela mesma conferência, com o mesmo limiar.

Incluir um tipo é incluir uma entrada no `REPERTORIO`: descrição, regras e parâmetros de base.

## O bot

O `BotA2` recebe só a `BordaObservada` e só lê `RespostaBorda`. Nenhum módulo de A2 importa o
núcleo ou a simulação (há um teste que confere isso). Dentro da abertura, ele reage ao que as
respostas mostram, como um script faria:

- o 429 barra a origem até o próximo tick (com R6 ligado, a recusa genérica também);
- com R6, a recusa ao reservar não diz o motivo: pode ser um 429 passageiro ou um limite que
  não vai vagar (o limite por conta também chega assim). A espera da conta dobra a cada recusa
  seguida, de 10 até 320 ticks, e volta ao normal no primeiro sucesso;
- `LIMITE_INGRESSOS` ensina o limite por conta, porque o detalhe traz o número;
- `LIMITE_RESERVAS` ensina que existe um teto de reservas ativas (R2). Se a conta já tinha
  reserva, o teto é por conta; se não tinha, é do cluster. O bot passa a respeitar o teto em vez
  de insistir;
- uma reserva que expira devolve o ingresso num instante que o bot conhece (PE3). Quem monitora
  a disponibilidade tenta reservá-lo de novo na hora;
- com R6, a recusa ao pagar também não diz o motivo: pode ser um 429 ou uma reserva que já não
  vale. O bot tenta de novo no máximo três vezes, com espera de 10 e depois 20 ticks, e o
  ingresso cujo pagamento foi recusado não volta aos alvos da recaptura. O 429 explícito (R6
  desligado) só adia a tentativa para o tick seguinte.

O ritmo é o de `requisicoes_por_minuto`: o bot acumula `rpm / 60` requisições por tick e não
passa disso. As origens são usadas em rodízio, e as contas são distribuídas entre os clusters.

## Avaliação da rodada

A2 avalia a rodada só pela `ObservacaoA2`, seguindo a condição econômica do 3.3:

```text
ganho = revenda dos ingressos comprados − valor pago
        − contas − origens − pré-autorizações − contas perdidas
```

Os preços de revenda e os custos estão em `[a2]` de `config/parametros.toml`. São ilustrativos,
como no T1. A conta fica em `EconomiaA2` (`receita` e `custo`), usada pela avaliação de A2 e
pelos indicadores.

Para isso, a `ObservacaoA2` ganhou quatro campos opcionais: `comprados_por_setor` e
`valor_pago` (o setor vem da lista de disponíveis que o próprio bot consultou; o valor, da
resposta do pagamento), `contas_cadastradas` e `origens_usadas`. Tudo sai das respostas que o
bot recebeu. O campo `contas_canceladas`, que já existia, passa a contar as contas de A2 com
venda cancelada na rodada: quem tem a venda cancelada perde o ingresso e é avisado, então A2
sabe quais contas foram atingidas, mas não por quê. Para os cancelamentos da moderação de A3
entrarem, a orquestração monta o resultado depois dela (ver "Como usar").

### A estimativa de A2 e o `ganho_a2` dos indicadores

A avaliação acima é a **estimativa** de A2: é com ela que ele decide. `Indicadores.ganho_a2`,
que vai para a análise (#13), usa a mesma conta com a verdade da rodada
(`simulacao/indicadores.py::ganho_real_a2`): o setor real de cada ingresso que terminou com
A2, tudo o que ele pagou (a venda cancelada não é reembolsada), as contas cadastradas, as
origens usadas e as pré-autorizações. As duas diferem quando A2 não vê tudo:

- um ingresso que veio da fila não passou pela lista, então A2 não sabe o setor
  (`Setor.DESCONHECIDO`) e o avalia como pista, o mais barato;
- um ingresso cancelado continua na conta de A2 como comprado, mas não rende revenda.

Sem fila nem cancelamento, a estimativa e o ganho real coincidem (há um teste para cada caso).
A simulação não importa nada de `a2/`.

## Decisão

### Política offline

Roda sem chave de API e substitui o LLM quando o guardrail rejeita a saída dele.

- **Primeira rodada:** `INTENSIVO` com poucas contas. Sem observação, as regras anunciadas
  são só o limite por conta e o prazo; é a célula Intensivo × Permitir do jogo estático. É a
  única escolha que não sai de um sinal, porque ainda não há nada observado; a partir da
  segunda rodada, tudo sai do histórico.
- **O ganho não caiu:** mantém o tipo e recalibra os parâmetros pelo que aprendeu. Se um 429
  revelou o limiar, por exemplo, opera a 80% dele, com mais origens.
- **O tipo não cabe no limiar visto:** troca, mesmo que o ganho não tenha caído. Um tipo só
  entra se, calibrado, passa no guardrail com o limiar que A2 já viu (`cabe`). O caso típico é o
  `INTENSIVO`: ele precisa de mais de 30 req/min em até metade das contas, e com um limiar por
  conta baixo (5 requisições a cada 60 s, por exemplo) isso fica acima do limiar em qualquer
  calibragem. Ele então sai da disputa, como os tipos que já renderam menos.
- **O ganho caiu** (ou a primeira rodada deu prejuízo): troca de tipo. O tipo novo sai dos
  sinais da última observação:

| Sinal na `ObservacaoA2` | O que A2 infere | Prefere |
|---|---|---|
| Contas canceladas | As contas correlacionadas foram descobertas | `COMPRAR`, `REGULAR` |
| Monitorou, as reservas expiraram e não recapturou nada, ou recebeu ofertas da fila | O ingresso devolvido vai para a fila (R1) | `OCUPAR_FILA` |
| `LIMITE_RESERVAS` ou custo de pré-autorização | Reter ficou limitado ou caro (R2, R3) | `PULVERIZAR_CONTAS`, `COMPRAR` |
| 429 ou recusa genérica | Há limite de ritmo (com R6, sem saber qual) | `PULVERIZAR_CONTAS`, `COMPRAR` |
| Recapturas | A devolução é pública e previsível (PE3) | `IMOBILIZACAO_RECAPTURA` |

Tipos que já renderam menos que o resultado atual ficam de fora. Quando nenhum sinal decide, a
troca segue uma ordem: primeiro os tipos que já renderam mais que o resultado atual, do melhor
para o pior; depois os que A2 ainda não testou, pelos ingressos que os parâmetros de base de
cada um conseguem pagar (contas × fração paga). Essa ordem só entra quando o resultado piorou e
a observação não aponta nenhuma barreira, e ela muda com o histórico; não é uma lista
executada em sequência. Ainda assim, entre os tipos não testados, a posição de cada um vem dos
parâmetros de base, que são fixos. É a parte da política offline que menos sai da observação,
e a justificativa diz quando foi ela que decidiu ("nenhum sinal decide"). A justificativa
também registra a comparação de ganhos, os sinais vistos e os ajustes feitos.

A troca acontece em qualquer queda, como a issue pede, e a revisão do PR decidiu mantê-la assim.
O ruído é real: na rodada 5 do exemplo offline abaixo, a troca veio só do custo da
pré-autorização, e a comparação é sempre com a rodada anterior, mesmo quando A3 mudou a política
entre as duas. Uma tolerância muda a política offline, e por isso fica para uma issue própria.

### Agente com LLM

`AgenteA2` com um modelo cria um agente Agno com:

- **instruções** com o objetivo de A2, a economia, o repertório, os limites e a regra de
  adaptar-se ao que observou;
- **tools** `ler_observacao` (a última `ObservacaoA2` e a avaliação dela) e `ler_historico`
  (estratégia, respostas e ganho de cada rodada anterior). Nada além do que está na
  `ObservacaoA2`;
- **saída estruturada** `EstrategiaA2` (`output_schema`). O Claude tem saída estruturada nativa
  e a usa junto com as tools. O Groq não aceita o "modo JSON" do Agno junto com tools (erro 400
  visto na validação com a chave real); por isso, para modelos sem saída nativa, o agente decide
  com as tools e responde em texto, e um `parser_model` (o mesmo modelo, chamado sem tools)
  converte a resposta no schema. É uma chamada a mais por rodada;
- **memória entre rodadas**: `InMemoryDb` com o histórico das decisões no contexto. As leituras
  das rodadas anteriores não voltam (`max_tool_calls_from_history=0`): `ler_historico` já as
  resume, e repeti-las fez o contexto passar do limite de 8000 tokens por minuto do plano
  gratuito do Groq na rodada 5 (#23).

A saída passa pelo guardrail. Se for rejeitada, o log recebe `estrategia_rejeitada_a2` com os
problemas e a saída original, e a política offline decide no lugar. Se o provedor falhar, o log
recebe `falha_modelo_a2` e acontece o mesmo. Nos dois casos, o pedido da rodada seguinte avisa ao
LLM que a decisão dele **não** foi executada, por quê, e qual estratégia o bot executou. Sem
isso, a memória do Agno guardaria a resposta rejeitada como se ela tivesse rodado.

O agente segue duas regras de acesso e ordem:

- **Só o que A2 pode saber.** O `AgenteA2` recebe os `Parametros` da simulação, mas fica só com
  a `InformacaoA2`: a economia de A2, os limites dele e os preços anunciados do lote. A política
  de A3 e a população A1 não chegam ao agente nem ao prompt.
- **Uma decisão por rodada, em ordem.** `decidir(n)` só vale depois de `observar` a rodada n - 1.
  Decidir a mesma rodada duas vezes, pular uma rodada ou observar uma rodada diferente da que foi
  decidida levanta `ValueError`.

### O que vai para o log

Toda decisão gera um evento `decisao_a2` (quem `A2`, tick 0 da rodada) com:

- `fonte`: `llm` ou `offline` (`Fonte`);
- `substituiu`: `null`, `guardrail` ou `falha_modelo` (`Substituicao`: por que a política
  offline entrou no lugar do LLM);
- `estrategia` e `justificativa`.

A estratégia da política offline também passa pelo guardrail. Como ela só escolhe tipos que cabem
no limiar visto, a conferência só falha se nenhum tipo cabe (um limiar abaixo de 1 req/min mesmo
dividido por todas as contas ou origens). Nesse caso não há o que pôr no lugar: o bot executa a
estratégia assim mesmo, e o log recebe `estrategia_offline_fora_do_guardrail_a2` com os problemas.

Sem um log da orquestração, o agente cria o seu (`AgenteA2.log`), e a rejeição vai para ele: ela
nunca fica só em memória. `AgenteA2.decisoes` guarda cada `DecisaoA2`, inclusive os problemas
apontados pelo guardrail ou o erro do provedor.

## Exemplo: três rodadas com o Groq

Validação com a chave real do Groq (semente 42), com A3 endurecendo a política à mão.
As três decisões vieram do LLM, sem nenhuma substituição. Ela rodou antes da revisão do PR,
com o `modelos.py` da primeira versão (`7d104c0`), que lia o `.env` por conta própria; hoje a
escolha do provedor é o `criar_modelo()` do #17, e as chaves entram pelo `--env-file`:

| Rodada | Política de A3 | Decisão do LLM | Ingressos de A2 (premium) | Ganho de A2 |
|-:|---|---|---|-:|
| 1 | Nenhum controle | `REGULAR`, 2 contas, 20 req/min: "primeira rodada, sem observação; coletar dados sem arriscar bloqueio" | 8 (5) | 3 645 |
| 2 | Limite de requisições | `INTENSIVO`, 2 contas, 80 req/min: "nenhum 429 ou bloqueio; aumentar a captura do premium" | 8 (8) | 5 565 |
| 3 | Limite + R1 + R2 + R3 | `PULVERIZAR_CONTAS`, 6 contas, 2 clusters, 2 origens, 600 req/min | 24 (19) | 13 260 |

Como LLM não é determinístico, outra execução pode decidir diferente. A rodada 3 levou cerca de
80 s, provavelmente por espera no limite de requisições do plano gratuito do Groq.

## Exemplo: cinco rodadas em modo offline

Semente 42, com A3 endurecendo a política a cada rodada (política escolhida à mão, só para
ilustrar):

| Rodada | Política de A3 | Estratégia de A2 | Ingressos de A2 (premium) | Ganho de A2 |
|-:|---|---|---|-:|
| 1 | Nenhum controle | `INTENSIVO`, 5 contas, 1 origem, 600 req/min | 20 (19) | 13 280 |
| 2 | Limite de requisições | `INTENSIVO` (o ganho não tinha caído) | 20 (12) | 8 800 |
| 3 | Limite + R1 + R2 | `PULVERIZAR_CONTAS`, 10 contas e 10 origens a 24 req/min cada | 40 (18) | 13 720 |
| 4 | Limite + R1 + R2 + R3 + R6 | `PULVERIZAR_CONTAS` (o ganho não tinha caído) | 40 (18) | 13 320 |
| 5 | R1 + R2 + R6 | `COMPRAR` (a pré-autorização derrubou o ganho) | 40 (16) | 12 440 |

Na rodada 2, o 429 explícito entregou o limiar (30 requisições a cada 60 s por origem), e a
rodada 3 já opera abaixo dele: é a lição da rodada 1 do 3.3, agora nos números.

## O que os testes mostraram sobre os controles

Estas observações interessam a A3 (#11) e à análise (#13):

- **O R2 não alcança quem paga na hora.** O teto é de reservas *ativas*. Um bot que paga cada
  reserva assim que a obtém nunca acumula duas; o R2 só pesa sobre quem retém.
- **O R1 depende de haver alguém elegível na fila.** Com `IMOBILIZACAO_RECAPTURA` e só o R1
  ligado (semente 42), 15 compradores A1 entraram na fila e logo foram atendidos. Depois disso,
  49 ingressos expirados voltaram ao público (DA1, a fila acabou) e A2 os recapturou. O R1
  sozinho não fecha a recaptura quando A1 já desistiu.
- **Com 100 ingressos, `OCUPAR_FILA` pode não receber oferta nenhuma.** Na semente 42, com R1 e
  TTL de 120, foi o que aconteceu: as 10 contas de A2 enchem o limite de 4 pelo estoque público
  e deixam de ser elegíveis. Com um lote de 30, a mesma estratégia recebeu 8 ofertas. Ela pesa
  quando o lote é menor que a soma dos limites das contas.
- **Sem cancelamento a posteriori, comprar com muitas contas é o melhor para A2.** É o que o 3.3
  previa: a disputa passa a ser por identidades (P1), e o que muda isso é o custo de perder
  contas (#11).

## Critérios de aceite da #10

- **A2 só age pela Borda e só vê a `ObservacaoA2`:** o bot recebe a `BordaObservada` e nenhum
  módulo de A2 importa o núcleo ou a simulação. `AgenteA2.observar` recusa o `ResultadoRodada`
  e os `Indicadores`, e as tools só devolvem campos da `ObservacaoA2`.
- **Toda decisão registra a justificativa:** evento `decisao_a2` em todos os modos; o guardrail
  rejeita justificativa vazia.
- **A política offline muda de estratégia quando o resultado piora:**
  `test_criterio_politica_offline_muda_de_estrategia_quando_o_resultado_piora`.
- **Teste de fumaça do agente com modelo falso:** `tests/modelo_falso.py` (o mesmo de A3)
  simula o modelo no Agno seguindo um roteiro: cada passo chama uma tool ou devolve uma
  resposta, sem chave e sem rede. Os testes simulam os dois caminhos: sem saída estruturada
  nativa, como o Groq (com parser), e com ela, como o Claude.

Os testes estão em `tests/test_a2_bot.py`, `tests/test_a2_decisao.py`, `tests/test_a2_agente.py`
e `tests/test_modelos.py` (escolha do provedor).

## Limitações

- O modo LLM foi validado com o Groq real em três rodadas. O Claude não foi testado com chave
  real. A espera e nova tentativa no limite de requisições do provedor fica para a #12.
- Os preços de revenda e os custos são ilustrativos.
- `contas_canceladas` só conta os cancelamentos feitos até a montagem do resultado. Se a
  moderação de A3 acontecer depois, A2 não fica sabendo naquela rodada (#12).
- A2 não vê o setor do ingresso que veio da fila e o avalia como pista: a estimativa dele sai
  menor que o ganho real nesses casos.
