"""Agente A2, o comprador adversarial (#10).

Uso pela orquestração (#12), uma rodada::

    from ingresso_adversarial.a2 import AgenteA2, BotA2
    from ingresso_adversarial.modelos import criar_modelo

    a2 = AgenteA2(parametros, modelo=criar_modelo(), log=log)  # modelo None = offline
    estrategia = a2.decidir(numero)                             # uma decisão por rodada
    abertura = executar_abertura(numero, politica, BotA2(estrategia), parametros, semente, log)
    # ... a moderação de A3 (#11) entra aqui, antes de montar o resultado
    resultado = montar_resultado(abertura, politica, estrategia)
    a2.observar(resultado.observacao_a2)                        # A2 só vê a ObservacaoA2
"""

from .agente import AgenteA2, DecisaoA2, Fonte, InformacaoA2, Substituicao
from .avaliacao import AvaliacaoA2, RegistroA2, avaliar
from .bot import BotA2
from .guardrail import validar
from .limiar import LimiarVisto
from .politica_offline import decidir as decidir_offline
from .repertorio import REPERTORIO, LimitesA2

__all__ = [
    "REPERTORIO",
    "AgenteA2",
    "AvaliacaoA2",
    "BotA2",
    "DecisaoA2",
    "Fonte",
    "InformacaoA2",
    "LimiarVisto",
    "LimitesA2",
    "RegistroA2",
    "Substituicao",
    "avaliar",
    "decidir_offline",
    "validar",
]
