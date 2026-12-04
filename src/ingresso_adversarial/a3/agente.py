"""Agente A3 (plataforma) com Agno: decide a política uma vez por rodada (#11, D1).

Fim de cada rodada, nesta ordem (a orquestração, #12, chama):

1. ``analisar(abertura)``: o Detector lê a telemetria e recomenda (DA4; falha vira
   recomendação vazia, critério 5);
2. ``moderar(abertura, recomendacao)``: cancela as vendas de cluster confirmado, com
   evidência e caminho de contestação (INV7);
3. ``completar_observacao(...)``: põe na ``ObservacaoA3`` as contas marcadas e as contestações;
4. ``decidir(observacao, recomendacao, log)``: o LLM lê os indicadores pela tool, propõe a
   ``PoliticaA3`` da próxima rodada e os guardrails aprovam ou rejeitam.

Sem modelo (nenhuma chave, D3), ou se o modelo falhar, a decisão vem da política offline.
O agente guarda as rodadas anteriores na sessão (memória entre rodadas) para perceber se
a última mudança ajudou ou só criou custo. Da memória volta só o resumo de cada rodada (nota e
controles) e a resposta de A3: os indicadores completos das rodadas anteriores passavam do
limite de tokens por minuto do Groq a partir da rodada 4 (#21).
"""

import json
import logging
from collections import deque
from dataclasses import replace
from typing import Any

from agno.agent import Agent
from agno.db.in_memory import InMemoryDb
from agno.models.base import Model
from agno.run.base import RunStatus

from ..contratos import ObservacaoA3, PoliticaA3
from ..eventos import Log
from ..simulacao import Abertura
from . import guardrails as g
from .avaliacao import avaliar_rodada
from .detector import AnalisaTelemetria, Detector, Recomendacao, detectar_com_seguranca
from .guardrails import aprovar_politica
from .moderacao import Moderacao
from .politica_offline import politica_offline

logger = logging.getLogger(__name__)

# Rodadas anteriores que voltam ao contexto: o bastante para ver a tendência da nota.
RODADAS_NA_MEMORIA = 5

# Contagens por id crescem com a população e não mudam a política: o Detector já as resume nos
# sinais e nas contas marcadas.
CAMPOS_FORA_DOS_INDICADORES = {"politica", "conversao_por_cluster", "conversao_por_conta", "vendidos_por_cluster"}

INSTRUCOES = [
    "Você é A3, a plataforma que vende os ingressos de um show. Seu objetivo é distribuir o "
    "lote pelas regras anunciadas (até 4 ingressos por pessoa) sem bloquear quem compra de verdade.",
    "Você não sabe quem é comprador legítimo (A1) e quem é cambista (A2): só vê telemetria com "
    "ids opacos. Um cambista pode reservar sem pagar para prender o estoque e recapturar os "
    "ingressos quando expiram, ou comprar rápido com várias contas.",
    "Falso positivo custa caro: cada controle cria atrito para quem é legítimo (desistências, "
    "cobrança na pré-autorização, espera na fila). Ligue um controle só quando os indicadores "
    "mostrarem o ataque que ele combate, e desligue o que não está ajudando.",
    "Controles: limite_requisicoes (taxa de requisições; use por='conta'), r1 (ingresso expirado "
    "vai para a fila em vez do público: quebra a recaptura em ciclos), r2 (limite de reservas "
    "ativas por conta e por cluster), r3 (pré-autorização com custo: barra quem não tem cartão), "
    "r4 (prorrogação única para quem começou a pagar), r5 (rebaixa na fila quem deixa reservas "
    "expirar), r6 (mensagem genérica: esconde qual limite disparou). Também pode mudar ttl e "
    "limite_por_conta.",
    f"Limites que a plataforma aceita: ttl entre {g.TTL_MINIMO} e {g.TTL_MAXIMO}; limite_por_conta "
    f"entre 1 e {g.LIMITE_POR_CONTA_ANUNCIADO}; limite de requisições de pelo menos 1 a cada "
    f"{g.TICKS_POR_REQUISICAO_A1} ticks; r5 com limiar de pelo menos {g.LIMIAR_EXPIRACOES_MINIMO}. "
    "Política fora disso é rejeitada e a anterior continua valendo.",
    "Antes de decidir, chame a tool ler_indicadores. Compare a nota da avaliação com a das "
    "rodadas anteriores (rodadas_anteriores) para saber se a sua última mudança ajudou.",
    "Responda com a política completa da próxima rodada e uma justificativa curta que cite os "
    "indicadores que motivaram cada mudança.",
]


def _resumo_da_rodada(obs: ObservacaoA3) -> dict[str, Any]:
    """O que fica de uma rodada para as seguintes: a nota e os controles que estavam ligados."""
    return {"rodada": obs.rodada, "nota": avaliar_rodada(obs).nota, "controles": obs.politica.controles_ligados()}


def _situacao(obs: ObservacaoA3, recomendacao: Recomendacao, anteriores: list[dict[str, Any]]) -> str:
    """O que a tool entrega ao LLM: observação, avaliação, recomendação do Detector e o resumo das rodadas anteriores."""
    return json.dumps(
        {
            "observacao": obs.model_dump(exclude=CAMPOS_FORA_DOS_INDICADORES),
            "politica_vigente": obs.politica.model_dump(),
            "avaliacao": avaliar_rodada(obs).model_dump(),
            "detector": recomendacao.model_dump(),
            "rodadas_anteriores": anteriores,
        },
        ensure_ascii=False,
    )


class AgenteA3:
    def __init__(self, modelo: Model | None, detector: AnalisaTelemetria | None = None):
        self.detector = detector or Detector()
        self._situacao_da_rodada = "{}"
        self._rodadas_anteriores: deque[dict[str, Any]] = deque(maxlen=RODADAS_NA_MEMORIA)
        self.agente = None if modelo is None else self._criar_agente(modelo)

    def _criar_agente(self, modelo: Model) -> Agent:
        def ler_indicadores() -> str:
            """Lê os indicadores da rodada que terminou: telemetria, avaliação de 0 a 1 e a recomendação do Detector."""
            return self._situacao_da_rodada

        # Sem saída estruturada nativa (o Groq, por exemplo), o Agno pediria "modo JSON", que o
        # provedor não aceita junto com tools. Nesse caso, o modelo decide com a tool e responde
        # em texto, e uma segunda chamada, sem tools, converte a resposta na PoliticaA3.
        parser = None if modelo.supports_native_structured_outputs else replace(modelo)

        return Agent(
            name="A3",
            model=modelo,
            parser_model=parser,
            instructions=INSTRUCOES,
            tools=[ler_indicadores],
            output_schema=PoliticaA3,
            db=InMemoryDb(),
            session_id="a3",
            add_history_to_context=True,
            num_history_runs=RODADAS_NA_MEMORIA,
            # Os indicadores antigos voltam só como resumo, em rodadas_anteriores.
            max_tool_calls_from_history=0,
        )

    # ---- fim da rodada ----

    def analisar(self, abertura: Abertura) -> Recomendacao:
        return detectar_com_seguranca(self.detector, abertura.telemetria, abertura.plataforma.log)

    def moderar(self, abertura: Abertura, recomendacao: Recomendacao) -> Moderacao:
        moderacao = Moderacao(abertura.plataforma)
        for cluster in recomendacao.clusters_confirmados:
            moderacao.cancelar_cluster(cluster, recomendacao)
        return moderacao

    @staticmethod
    def completar_observacao(
        obs: ObservacaoA3, recomendacao: Recomendacao, moderacao: Moderacao | None = None
    ) -> ObservacaoA3:
        contestacoes = moderacao.contestacoes() if moderacao else obs.contestacoes
        return obs.model_copy(update={"contas_marcadas": recomendacao.contas_marcadas, "contestacoes": contestacoes})

    # ---- decisão ----

    def _proposta_do_llm(self, obs: ObservacaoA3, log: Log) -> PoliticaA3 | dict[str, Any] | None:
        """Pede a política ao LLM. Devolve None se o modelo falhou (o chamador usa a offline)."""
        prompt = f"A rodada {obs.rodada} terminou. Leia os indicadores e decida a política da rodada {obs.rodada + 1}."
        execucao = self.agente.run(prompt)
        # O Agno não levanta a falha do modelo: devolve status de erro com a mensagem no conteúdo.
        if execucao.status == RunStatus.error:
            logger.warning("Modelo de A3 falhou na rodada %s: %s", obs.rodada, execucao.content)
            log.registrar("a3_modelo_falhou", quem="A3", erro=str(execucao.content))
            return None
        return execucao.content

    def decidir(self, obs: ObservacaoA3, recomendacao: Recomendacao, log: Log) -> PoliticaA3:
        if self.agente is None:
            return aprovar_politica(politica_offline(obs, recomendacao), obs.politica, log, origem="offline")

        self._situacao_da_rodada = _situacao(obs, recomendacao, list(self._rodadas_anteriores))
        self._rodadas_anteriores.append(_resumo_da_rodada(obs))
        proposta = self._proposta_do_llm(obs, log)
        if proposta is None:
            return aprovar_politica(politica_offline(obs, recomendacao), obs.politica, log, origem="offline")
        if isinstance(proposta, str):
            proposta = self._interpretar_texto(proposta, log)
            if proposta is None:
                return obs.politica
        return aprovar_politica(proposta, obs.politica, log, origem="llm")

    def _interpretar_texto(self, texto: str, log: Log) -> dict[str, Any] | None:
        """O Agno não conseguiu converter a saída: tenta JSON; senão, rejeita e registra."""
        try:
            dados = json.loads(texto)
        except json.JSONDecodeError:
            dados = None
        if isinstance(dados, dict):
            return dados
        log.registrar(
            "politica_rejeitada",
            quem="A3",
            origem="llm",
            proposta={"texto": texto},
            violacoes=["saída não estruturada: o modelo não devolveu uma PoliticaA3"],
        )
        return None
