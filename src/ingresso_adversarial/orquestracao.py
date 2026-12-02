"""Orquestração das rodadas (#12): o ciclo adaptativo do 3.3 rodando.

Responsabilidades:
- Fazer A2 e A3 decidirem no início de cada rodada, ao mesmo tempo: nenhum vê a escolha
  do outro, cada um só conhece o resultado das rodadas anteriores.
- Executar a rodada, deixar A3 analisar e moderar, e devolver a cada agente só a sua
  observação.
- Registrar tudo num único log por execução, com os indicadores de cada rodada.
"""

from dataclasses import dataclass, field

from agno.models.base import Model

from .a2 import AgenteA2, BotA2
from .a3.agente import AgenteA3
from .a3.detector import Recomendacao
from .config import Parametros
from .contratos import ObservacaoA3, ResultadoRodada
from .eventos import Log
from .simulacao import executar_abertura, montar_resultado


def _descrever(modelo: Model | None) -> str | None:
    """Provedor e id do modelo, para o log; ``None`` no modo offline."""
    return None if modelo is None else f"{modelo.provider}:{modelo.id}"


@dataclass
class Execucao:
    """O que uma execução produziu: o log completo e o resultado de cada rodada."""

    log: Log
    resultados: list[ResultadoRodada] = field(default_factory=list)


def executar(
    parametros: Parametros,
    modelo_a2: Model | None = None,
    modelo_a3: Model | None = None,
    log: Log | None = None,
) -> Execucao:
    """Executa as rodadas de ``parametros.simulacao`` com a mesma semente em todas.

    A semente é a mesma em todas as rodadas: a população A1 se repete, e a diferença
    entre uma rodada e outra vem só das decisões de A2 e A3.

    Args:
        parametros: Parâmetros da simulação (rodadas, semente, lote, população).
        modelo_a2: Modelo de A2; ``None`` usa a política offline.
        modelo_a3: Modelo de A3; ``None`` usa a política offline.
        log: Log a preencher; ``None`` cria um. Passá-lo deixa quem chama gravar as
            rodadas já concluídas mesmo se a execução for interrompida.

    Returns:
        O log e os resultados de cada rodada.
    """
    semente = parametros.simulacao.semente
    log = Log() if log is None else log
    a2 = AgenteA2(parametros, modelo=modelo_a2, log=log)
    a3 = AgenteA3(modelo_a3)
    execucao = Execucao(log)
    # Sem hora real nos metadados: a mesma semente tem de gerar o mesmo log.
    log.registrar(
        "execucao",
        quem="sistema",
        modo="offline" if modelo_a2 is None and modelo_a3 is None else "llm",
        modelos={"A2": _descrever(modelo_a2), "A3": _descrever(modelo_a3)},
        semente=semente,
        rodadas=parametros.simulacao.rodadas,
        parametros=parametros.model_dump(mode="json"),
    )

    politica = parametros.politica_inicial
    anterior: tuple[ObservacaoA3, Recomendacao] | None = None
    for numero in range(1, parametros.simulacao.rodadas + 1):
        # Decisões simultâneas: as duas usam só o que a rodada anterior mostrou.
        log.rodada, log.tick = numero, 0
        if anterior is not None:
            politica = a3.decidir(*anterior, log)
        estrategia = a2.decidir(numero)

        abertura = executar_abertura(numero, politica, BotA2(estrategia), parametros, semente, log)
        recomendacao = a3.analisar(abertura)
        moderacao = a3.moderar(abertura, recomendacao)
        # Depois da moderação, para os cancelamentos chegarem à observação de A2.
        resultado = montar_resultado(abertura, politica, estrategia)
        observacao_a3 = AgenteA3.completar_observacao(resultado.observacao_a3, recomendacao, moderacao)
        resultado = resultado.model_copy(update={"observacao_a3": observacao_a3})

        a2.observar(resultado.observacao_a2)
        anterior = (observacao_a3, recomendacao)
        log.registrar("resultado_rodada", quem="sistema", **resultado.model_dump(mode="json"))
        execucao.resultados.append(resultado)
    return execucao
