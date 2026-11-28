"""Agente A2, o comprador adversarial (#10).

Uso pela orquestração (#12), uma rodada::

    from ingresso_adversarial.a2 import AgenteA2, BotA2
    from ingresso_adversarial.modelos import modelo_do_ambiente

    a2 = AgenteA2(parametros, modelo=modelo_do_ambiente(), log=log)  # modelo None = offline
    estrategia = a2.decidir(numero)                                    # uma decisão por rodada
    resultado = executar_rodada(numero, politica, estrategia, BotA2(estrategia), parametros, semente, log)
    a2.observar(resultado.observacao_a2)                               # A2 só vê a ObservacaoA2
"""

from .agente import AgenteA2, InformacaoA2
from .avaliacao import AvaliacaoA2, RegistroA2, avaliar
from .bot import BotA2
from .guardrail import validar
from .politica_offline import decidir as decidir_offline
from .repertorio import REPERTORIO, LimitesA2

__all__ = [
    "REPERTORIO",
    "AgenteA2",
    "AvaliacaoA2",
    "BotA2",
    "InformacaoA2",
    "LimitesA2",
    "RegistroA2",
    "avaliar",
    "decidir_offline",
    "validar",
]
