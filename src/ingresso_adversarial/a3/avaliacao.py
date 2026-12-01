"""Avaliação da rodada do ponto de vista de A3 (#11).

A3 não sabe quem é A1 e quem é A2, então avalia só com a ``ObservacaoA3``. Os
``Indicadores`` (a verdade da rodada) ficam para a análise (#13) e nunca entram aqui.

Cada componente vai de 0 (ruim) a 1 (bom):

- **venda**: parte do lote que foi vendida;
- **justiça**: parte do lote que não passou do limite anunciado por pessoa (cluster);
- **estoque livre**: quanto do lote, em média, não ficou preso em reserva;
- **atrito baixo**: quantos dos que reservaram não desistiram (indício do custo para A1).

A nota pondera os componentes e desconta o custo de cada controle ligado: toda defesa
cria atrito, mesmo quando o atrito ainda não aparece nos números.
"""

from pydantic import BaseModel

from ..contratos import ObservacaoA3
from .guardrails import LIMITE_POR_CONTA_ANUNCIADO

# Justiça pesa mais: é o objetivo declarado de A3 (distribuir pelas regras anunciadas).
PESOS = {"venda": 0.25, "justica": 0.30, "estoque_livre": 0.25, "atrito_baixo": 0.20}
# Pequeno o bastante para um controle que funciona compensar; grande o bastante para não ligar tudo.
CUSTO_POR_CONTROLE = 0.02


class AvaliacaoA3(BaseModel):
    rodada: int
    venda: float
    justica: float
    estoque_livre: float
    atrito_baixo: float
    custo_controles: float
    nota: float

    def resumo(self) -> str:
        return (
            f"rodada {self.rodada}: venda {self.venda:.2f}, justiça {self.justica:.2f}, "
            f"estoque livre {self.estoque_livre:.2f}, atrito baixo {self.atrito_baixo:.2f}, "
            f"custo dos controles {self.custo_controles:.2f} -> nota {self.nota:.3f}"
        )


def _venda(obs: ObservacaoA3) -> float:
    lote = obs.vendidos + obs.nao_vendidos
    return obs.vendidos / lote if lote else 0.0


def _justica(obs: ObservacaoA3) -> float:
    if not obs.vendidos:
        return 1.0
    acima = sum(max(0, n - LIMITE_POR_CONTA_ANUNCIADO) for n in obs.vendidos_por_cluster.values())
    return 1 - acima / obs.vendidos


def _estoque_livre(obs: ObservacaoA3) -> float:
    if not obs.estoque_retido:
        return 1.0
    return 1 - sum(obs.estoque_retido) / len(obs.estoque_retido)


def _atrito_baixo(obs: ObservacaoA3) -> float:
    contas = len(obs.conversao_por_conta)  # contas que chegaram a reservar
    if not contas:
        return 1.0
    return max(0.0, 1 - obs.desistencias / contas)


def avaliar_rodada(obs: ObservacaoA3) -> AvaliacaoA3:
    componentes = {
        "venda": _venda(obs),
        "justica": _justica(obs),
        "estoque_livre": _estoque_livre(obs),
        "atrito_baixo": _atrito_baixo(obs),
    }
    custo = CUSTO_POR_CONTROLE * len(obs.politica.controles_ligados())
    nota = sum(PESOS[nome] * valor for nome, valor in componentes.items()) - custo
    return AvaliacaoA3(
        rodada=obs.rodada,
        **{nome: round(valor, 4) for nome, valor in componentes.items()},
        custo_controles=round(custo, 4),
        nota=round(nota, 4),
    )
