"""Simulação de uma abertura de vendas: população A1, rodada, telemetria e observações (#9).

Uso pela orquestração (#12)::

    from ingresso_adversarial.simulacao import executar_rodada

    resultado = executar_rodada(1, politica, estrategia, bot_a2, parametros, semente=42)
    resultado.observacao_a2   # vai para o agente A2
    resultado.observacao_a3   # vai para o agente A3
    resultado.indicadores     # só para a análise
"""

from ..config import Parametros
from ..contratos import EstrategiaA2, PoliticaA3, ResultadoRodada
from ..eventos import Log
from .identidades import Identidades, IdentidadesA2, LimiteDeContasA2
from .indicadores import calcular_indicadores, ganho_real_a2
from .observacoes import contas_com_venda_cancelada, observacao_a2, observacao_a3
from .rodada import Abertura, BordaObservada, ContaNaoEmitida, Participante, Pedido, executar_abertura

__all__ = [
    "Abertura",
    "BordaObservada",
    "ContaNaoEmitida",
    "Identidades",
    "IdentidadesA2",
    "LimiteDeContasA2",
    "Participante",
    "Pedido",
    "executar_abertura",
    "executar_rodada",
    "montar_resultado",
]


def montar_resultado(abertura: Abertura, politica: PoliticaA3, estrategia: EstrategiaA2) -> ResultadoRodada:
    """Monta as observações e os indicadores da abertura.

    Se A3 modera a rodada (#11), a orquestração chama isto depois da moderação: os
    cancelamentos feitos até aqui entram na observação de A2 e no ``ganho_a2``.
    """
    telemetria = abertura.telemetria
    contas_a2 = abertura.identidades.contas_de("A2")
    canceladas_a2 = len(contas_com_venda_cancelada(abertura.plataforma.log, abertura.numero, contas_a2))
    # Sem bot de A2 na rodada, não há ganho de A2.
    ganho_a2 = 0.0
    if abertura.pedidos_a2:
        ganho_a2 = ganho_real_a2(abertura.plataforma, abertura.numero, contas_a2, canceladas_a2)
    return ResultadoRodada(
        rodada=abertura.numero,
        semente=abertura.semente,
        politica=politica,
        estrategia=estrategia,
        observacao_a2=observacao_a2(abertura.numero, estrategia, abertura.pedidos_a2, abertura.ticks, canceladas_a2),
        observacao_a3=observacao_a3(abertura.numero, politica, telemetria),
        indicadores=calcular_indicadores(
            telemetria, abertura.identidades.contas_de("A1"), contas_a2, abertura.populacao, ganho_a2
        ),
        ticks=abertura.ticks,
    )


def executar_rodada(
    numero: int,
    politica: PoliticaA3,
    estrategia: EstrategiaA2,
    bot_a2: Participante | None,
    parametros: Parametros | None = None,
    semente: int | None = None,
    log: Log | None = None,
) -> ResultadoRodada:
    """Executa uma abertura de vendas e devolve as observações e os indicadores."""
    abertura = executar_abertura(numero, politica, bot_a2, parametros, semente, log)
    return montar_resultado(abertura, politica, estrategia)
