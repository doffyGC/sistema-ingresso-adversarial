"""Agente A2 (#10): decide a estratégia de cada rodada.

D1 (opção A): uma decisão por rodada. Com um modelo (D3), quem decide é um agente Agno:
instruções com o objetivo de A2, tools para ler a observação e o próprio histórico, saída
estruturada ``EstrategiaA2`` e memória entre rodadas. Sem modelo, decide a política offline.

Toda estratégia passa pelo guardrail, com o limiar que A2 já viu, venha ela do LLM ou da
política offline. Se a saída do LLM for rejeitada (ou o modelo falhar), a rejeição vai para o
log e a política offline decide no lugar. Toda decisão registra a justificativa.
Sem um log da orquestração, o agente cria o seu (``self.log``): a rejeição nunca fica só em
memória.

A2 só aprende pela ``ObservacaoA2``: ``observar`` recusa qualquer outra coisa, e as tools só
devolvem o que está nela (mais a avaliação econômica que A2 faz dela). O agente também não
guarda os ``Parametros`` da simulação: pega deles só o que A2 sabe antes de jogar
(``InformacaoA2``), e nunca a política de A3 nem a população A1.

Uma decisão por rodada, em ordem: ``decidir(n)`` só vale depois de observar a rodada n - 1.
"""

import json
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

from agno.models.base import Model
from pydantic import BaseModel

from ..config import EconomiaA2, Parametros
from ..contratos import EstrategiaA2, ObservacaoA2
from ..eventos import Log
from . import politica_offline
from .avaliacao import RegistroA2, avaliar
from .guardrail import validar
from .limiar import mais_recente
from .repertorio import LimitesA2, descrever_repertorio


@dataclass(frozen=True)
class InformacaoA2:
    """O que A2 sabe antes de jogar: a própria economia, os próprios limites e o que a venda anuncia."""

    economia: EconomiaA2
    limites: LimitesA2
    preco_premium: float  # preços de face: anunciados na venda
    preco_pista: float
    rodadas: int  # quantas aberturas A2 lembra (memória do agente)

    @classmethod
    def dos_parametros(cls, parametros: Parametros) -> "InformacaoA2":
        return cls(
            economia=parametros.a2.model_copy(),
            limites=LimitesA2.dos_parametros(parametros),
            preco_premium=parametros.lote.preco_premium,
            preco_pista=parametros.lote.preco_pista,
            rodadas=parametros.simulacao.rodadas,
        )


class Fonte(StrEnum):
    """Quem decidiu a estratégia da rodada."""

    LLM = "llm"
    OFFLINE = "offline"


class Substituicao(StrEnum):
    """Por que a política offline entrou no lugar do LLM."""

    GUARDRAIL = "guardrail"  # a saída do LLM foi rejeitada
    FALHA_MODELO = "falha_modelo"  # o modelo falhou ou não respondeu


class DecisaoA2(BaseModel):
    """Uma decisão de A2, como fica em memória e no log."""

    rodada: int
    fonte: Fonte
    substituiu: Substituicao | None = None
    estrategia: EstrategiaA2
    problemas: list[str] = []  # o que o guardrail apontou, se rejeitou
    erro: str | None = None  # a falha do modelo, se houve

    def para_o_log(self) -> dict[str, Any]:
        return {
            "fonte": self.fonte.value,
            "substituiu": self.substituiu.value if self.substituiu else None,
            "estrategia": self.estrategia.model_dump(mode="json"),
            "justificativa": self.estrategia.justificativa,
        }


def instrucoes(info: InformacaoA2) -> list[str]:
    economia = info.economia
    return [
        "Você é A2, um comprador adversarial (cambista) numa venda de ingressos de alta demanda. "
        "Seu objetivo é obter o máximo de ingressos de alto valor ao menor custo e risco, para revender.",
        f"Economia: o premium custa {info.preco_premium:.0f} e revende por {economia.revenda_premium:.0f}; a pista custa "
        f"{info.preco_pista:.0f} e revende por {economia.revenda_pista:.0f}. Cada conta custa {economia.custo_conta:.0f}, cada "
        f"origem (proxy) {economia.custo_origem:.0f}, cada conta perdida por cancelamento {economia.custo_conta_perdida:.0f}, e a "
        "pré-autorização de cartão, quando existe, é custo seu. Ganho = revenda − valor pago − esses custos.",
        "Você NÃO conhece as regras da plataforma. Você só vê o que a Borda respondeu ao seu bot: as categorias "
        "das respostas, os limiares que alguma resposta expôs, quantas reservas conseguiu, quantas expiraram, "
        "quantas recapturou, quantas ofertas da fila recebeu e o que comprou. Infira as regras a partir disso. "
        "A plataforma pode mudar as regras a cada rodada, sem aviso.",
        "A cada rodada você escolhe UMA estratégia; um bot determinístico a executa. Antes de decidir, use as "
        "ferramentas ler_observacao e ler_historico.",
        "Adapte-se ao que observou: não siga uma sequência fixa de estratégias. Se o ganho caiu, descubra pela "
        "observação o que barrou você e mude a ação. Se uma resposta revelou um limiar, opere abaixo dele. Se "
        "uma estratégia está funcionando, você pode mantê-la e só ajustar os parâmetros.",
        "Repertório (use só estes tipos):\n" + descrever_repertorio(info.limites),
        "Campos: num_contas, clusters_distintos (1 = todas as contas correlacionadas), origens_distintas (IPs), "
        "requisicoes_por_minuto (do bot inteiro), fracao_pagamento (parte das reservas que você paga), "
        "monitorar_disponibilidade (consultar a disponibilidade sem parar para recapturar), entrar_fila.",
        "Na justificativa, cite as evidências da observação (números e categorias) que levaram à escolha.",
        "Se o pedido da rodada avisar que sua decisão anterior foi rejeitada, saiba que ela NÃO foi executada: "
        "o bot executou a estratégia citada no aviso. Corrija o problema apontado.",
    ]


class AgenteA2:
    def __init__(
        self,
        parametros: Parametros | None = None,
        modelo: Model | None = None,
        log: Log | None = None,
        sessao: str = "a2",
    ):
        # Dos parâmetros da simulação, A2 fica só com o que pode saber (não os guarda inteiros).
        self.info = InformacaoA2.dos_parametros(parametros or Parametros())
        self.limites = self.info.limites
        self.log = log if log is not None else Log()
        self.historico: list[RegistroA2] = []
        # Cada decisão e, se o LLM foi substituído, os problemas ou o erro.
        self.decisoes: list[DecisaoA2] = []
        self.agente = self.criar_agente(modelo, sessao) if modelo is not None else None

    @property
    def modo(self) -> str:
        return "offline" if self.agente is None else "llm"

    # ------------------------------------------------------------------
    # O que A2 consegue ver
    # ------------------------------------------------------------------

    def observar(self, observacao: ObservacaoA2) -> RegistroA2:
        """Guarda a observação da rodada que acabou. Só aceita ``ObservacaoA2``."""
        if not isinstance(observacao, ObservacaoA2):
            raise TypeError(f"A2 só observa ObservacaoA2, não {type(observacao).__name__}")
        if any(r.observacao.rodada == observacao.rodada for r in self.historico):
            raise ValueError(f"A2 já observou a rodada {observacao.rodada}")
        pendente = self.decisoes[-1].rodada if len(self.decisoes) > len(self.historico) else None
        if pendente is not None and observacao.rodada != pendente:
            raise ValueError(f"A2 decidiu a rodada {pendente}, mas recebeu a observação da rodada {observacao.rodada}")
        registro = RegistroA2(observacao=observacao, avaliacao=avaliar(observacao, self.info.economia))
        self.historico.append(registro)
        return registro

    def ler_observacao(self) -> str:
        """Observação da última rodada (só as respostas da Borda ao seu bot) e a avaliação econômica dela."""
        if not self.historico:
            return json.dumps({"mensagem": "Nenhuma rodada ainda: esta é a primeira."}, ensure_ascii=False)
        ultimo = self.historico[-1]
        return json.dumps(
            {"observacao": ultimo.observacao.model_dump(mode="json"), "avaliacao": ultimo.avaliacao.model_dump(mode="json")},
            ensure_ascii=False,
        )

    def ler_historico(self) -> str:
        """Resumo de todas as rodadas anteriores: estratégia usada, o que conseguiu e o ganho."""
        resumo = []
        for r in self.historico:
            o = r.observacao
            resumo.append(
                {
                    "rodada": o.rodada,
                    "estrategia": o.estrategia.model_dump(mode="json", exclude={"justificativa"}),
                    "respostas_por_categoria": o.respostas_por_categoria,
                    "limiares_vistos": o.limiares_vistos,
                    "reservas_obtidas": o.reservas_obtidas,
                    "reservas_expiradas": o.reservas_expiradas,
                    "recapturas": o.recapturas,
                    "ofertas_da_fila": o.ofertas_da_fila,
                    "comprados_por_setor": o.comprados_por_setor,
                    "contas_canceladas": o.contas_canceladas,
                    "ganho": r.avaliacao.ganho,
                }
            )
        return json.dumps(resumo, ensure_ascii=False)

    # ------------------------------------------------------------------
    # Decisão
    # ------------------------------------------------------------------

    def criar_agente(self, modelo: Model, sessao: str):
        from agno.agent import Agent
        from agno.db.in_memory import InMemoryDb

        def ler_observacao() -> str:
            """Observação da última rodada (só as respostas da Borda ao seu bot) e a avaliação econômica dela."""
            return self.ler_observacao()

        def ler_historico() -> str:
            """Resumo de todas as rodadas anteriores: estratégia usada, o que conseguiu e o ganho."""
            return self.ler_historico()

        # Sem saída estruturada nativa (o Groq, por exemplo), o Agno pediria "modo JSON", que o
        # provedor não aceita junto com tools. Nesse caso, o modelo decide com as tools e
        # responde em texto, e uma segunda chamada, sem tools, converte a resposta no schema.
        parser = None if modelo.supports_native_structured_outputs else replace(modelo)

        return Agent(
            name="A2",
            model=modelo,
            parser_model=parser,
            instructions=instrucoes(self.info),
            tools=[ler_observacao, ler_historico],
            output_schema=EstrategiaA2,
            db=InMemoryDb(),  # memória entre rodadas: as decisões anteriores entram no contexto
            session_id=sessao,
            add_history_to_context=True,
            num_history_runs=self.info.rodadas,
            # As leituras antigas não voltam: ler_historico já resume as rodadas anteriores, e
            # repeti-las fez o contexto passar do limite de tokens por minuto do Groq (#23).
            max_tool_calls_from_history=0,
            telemetry=False,
        )

    def decidir(self, rodada: int) -> EstrategiaA2:
        """Escolhe a estratégia da rodada. Uma decisão por rodada, sempre com justificativa."""
        esperada = len(self.historico) + 1
        if len(self.decisoes) > len(self.historico):
            raise ValueError(f"A2 já decidiu a rodada {self.decisoes[-1].rodada}: falta observá-la")
        if rodada != esperada:
            raise ValueError(f"A2 decide uma vez por rodada, em ordem: a próxima decisão é da rodada {esperada}")

        limiar = mais_recente(registro.observacao for registro in self.historico)
        offline = politica_offline.decidir(self.historico, self.limites)
        _, problemas_offline = validar(offline, self.limites, limiar)
        if problemas_offline:
            # A política offline só escolhe tipos que cabem no limiar visto; isto só acontece se
            # nenhum cabe. O bot executa assim mesmo (não há o que pôr no lugar), mas fica no log.
            self.registrar("estrategia_offline_fora_do_guardrail_a2", rodada, problemas=problemas_offline)

        decisao = DecisaoA2(rodada=rodada, fonte=Fonte.OFFLINE, estrategia=offline)
        if self.agente is not None:
            saida, erro = self.perguntar_ao_modelo(rodada)
            if erro is not None:
                decisao.substituiu, decisao.erro = Substituicao.FALHA_MODELO, erro
                self.registrar("falha_modelo_a2", rodada, erro=erro)
            else:
                validada, problemas = validar(saida, self.limites, limiar)
                if validada is not None:
                    decisao.fonte, decisao.estrategia = Fonte.LLM, validada
                else:
                    decisao.substituiu, decisao.problemas = Substituicao.GUARDRAIL, problemas
                    self.registrar("estrategia_rejeitada_a2", rodada, problemas=problemas, saida=saida_como_texto(saida))

        self.decisoes.append(decisao)
        self.registrar("decisao_a2", rodada, **decisao.para_o_log())
        return decisao.estrategia

    def aviso_da_rodada_anterior(self) -> str:
        """Se a decisão anterior do LLM não foi executada, diz isso a ele (a memória do Agno não sabe)."""
        if not self.decisoes or self.decisoes[-1].substituiu is None:
            return ""
        anterior = self.decisoes[-1]
        resumo = anterior.estrategia.model_dump_json(exclude={"justificativa"})
        if anterior.substituiu == Substituicao.GUARDRAIL:
            motivo = "foi rejeitada pelo guardrail (" + "; ".join(anterior.problemas) + ")"
        else:
            motivo = f"não chegou: o modelo falhou ({anterior.erro})"
        return (
            f"Atenção: sua decisão da rodada {anterior.rodada} {motivo} e NÃO foi executada. "
            f"O bot executou a estratégia da política offline: {resumo}. "
        )

    def perguntar_ao_modelo(self, rodada: int) -> tuple[Any, str | None]:
        pedido = (
            f"{self.aviso_da_rodada_anterior()}Rodada {rodada}. Leia a observação e o histórico com as ferramentas "
            "e decida a EstrategiaA2 desta rodada, com a justificativa baseada no que você observou."
        )
        try:
            resposta = self.agente.run(pedido)
        except Exception as erro:  # o provedor pode cair, estourar o limite ou recusar
            return None, f"{type(erro).__name__}: {erro}"
        status = getattr(resposta, "status", None)
        if status is not None and getattr(status, "value", status) == "ERROR":
            return None, f"execução do agente terminou com erro: {saida_como_texto(resposta.content)}"
        return resposta.content, None

    def registrar(self, tipo: str, rodada: int, **dados: Any) -> None:
        # A decisão é tomada no início da rodada, antes do primeiro tick.
        self.log.rodada = rodada
        self.log.tick = 0
        self.log.registrar(tipo, quem="A2", **dados)


def saida_como_texto(saida: Any) -> str:
    """A saída rejeitada, como texto, para o log."""
    if hasattr(saida, "model_dump_json"):
        return saida.model_dump_json()
    if isinstance(saida, (dict, list)):
        return json.dumps(saida, ensure_ascii=False, default=str)
    return str(saida)
