"""Avaliação de uma rodada do ponto de vista de A2 (#10).

A2 só conhece a ``ObservacaoA2``: o que comprou, quanto pagou e quanto gastou para tentar.
O ganho segue a condição econômica do 3.3::

    ganho = revenda dos ingressos comprados − valor pago
            − contas − origens − pré-autorizações − contas perdidas

Não usa os ``Indicadores`` (a verdade da rodada): A2 não sabe quantos ingressos A1 conseguiu.
Por isso o ganho aqui é a **estimativa** de A2; o ``ganho_a2`` dos indicadores usa a mesma
conta (``EconomiaA2``), mas com o que de fato aconteceu.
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

    receita = economia.receita(observacao.comprados_por_setor)
    margem = receita - observacao.valor_pago
    ganho = margem - economia.custo(
        contas=observacao.contas_cadastradas,
        origens=observacao.origens_usadas,
        pre_autorizacao=observacao.custo_pre_autorizacao,
        contas_perdidas=observacao.contas_canceladas,
    )
    return AvaliacaoA2(
        ingressos=observacao.ingressos_comprados,
        receita_revenda=round(receita, 2),
        valor_pago=round(observacao.valor_pago, 2),
        margem=round(margem, 2),
        custo_contas=round(economia.custo_conta * observacao.contas_cadastradas, 2),
        custo_origens=round(economia.custo_origem * observacao.origens_usadas, 2),
        custo_pre_autorizacao=round(observacao.custo_pre_autorizacao, 2),
        custo_contas_perdidas=round(economia.custo_conta_perdida * observacao.contas_canceladas, 2),
        ganho=round(ganho, 2),
    )
