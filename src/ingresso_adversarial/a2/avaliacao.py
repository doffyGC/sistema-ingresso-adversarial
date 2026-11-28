"""Avaliação de uma rodada do ponto de vista de A2 (#10).

A2 só conhece a ``ObservacaoA2``: o que comprou, quanto pagou e quanto gastou para tentar.
O ganho segue a condição econômica do 3.3::

    ganho = revenda dos ingressos comprados − valor pago
            − contas − origens − pré-autorizações − contas perdidas

Não usa os ``Indicadores`` (a verdade da rodada): A2 não sabe quantos ingressos A1 conseguiu.
"""

from pydantic import BaseModel

from ..config import EconomiaA2
from ..contratos import ObservacaoA2


class AvaliacaoA2(BaseModel):
    ingressos: int
    receita_revenda: float
    valor_pago: float
    margem: float  # receita de revenda − valor pago
    custo_contas: float
    custo_origens: float
    custo_pre_autorizacao: float
    custo_contas_perdidas: float
    ganho: float


class RegistroA2(BaseModel):
    """Uma rodada na memória de A2: o que ele observou e quanto ganhou."""

    observacao: ObservacaoA2
    avaliacao: AvaliacaoA2


def avaliar(observacao: ObservacaoA2, economia: EconomiaA2) -> AvaliacaoA2:
    if not isinstance(observacao, ObservacaoA2):
        raise TypeError("A2 avalia a rodada só pela ObservacaoA2")

    revenda = {"premium": economia.revenda_premium, "pista": economia.revenda_pista}
    # Setor desconhecido (veio da fila sem passar pela lista): conta como pista, o mais barato.
    receita = sum(revenda.get(setor, economia.revenda_pista) * n for setor, n in observacao.comprados_por_setor.items())
    margem = receita - observacao.valor_pago
    custo_contas = economia.custo_conta * observacao.contas_cadastradas
    custo_origens = economia.custo_origem * observacao.origens_usadas
    custo_perdidas = economia.custo_conta_perdida * observacao.contas_canceladas
    ganho = margem - custo_contas - custo_origens - observacao.custo_pre_autorizacao - custo_perdidas
    return AvaliacaoA2(
        ingressos=observacao.ingressos_comprados,
        receita_revenda=round(receita, 2),
        valor_pago=round(observacao.valor_pago, 2),
        margem=round(margem, 2),
        custo_contas=round(custo_contas, 2),
        custo_origens=round(custo_origens, 2),
        custo_pre_autorizacao=round(observacao.custo_pre_autorizacao, 2),
        custo_contas_perdidas=round(custo_perdidas, 2),
        ganho=round(ganho, 2),
    )
