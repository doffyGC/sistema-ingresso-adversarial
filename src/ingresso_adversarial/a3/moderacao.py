"""Moderação de A3: cancelamento a posteriori e contestação (#11, INV7).

O cancelamento é a decisão mais grave de A3, porque tira de alguém um ingresso já pago.
Por isso ele tem três travas:

1. só vale para cluster **confirmado** pelo Detector (várias contas coordenadas), nunca
   para cluster só marcado nem com o Detector fora do ar (DA4, tabela de falhas);
2. registra a evidência (os sinais do Detector) e a política em vigor;
3. pode ser contestado: se a contestação chega enquanto o ingresso está livre, a venda
   volta ao dono; se outro já comprou, a contestação fica registrada como procedente. Se o
   dono está no limite por conta, a contestação não é gasta e ele pode tentar de novo.

A3 não muda o estoque: pede à Plataforma (``cancelar_venda`` e ``restaurar_venda``).
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from ..contratos import EstadoIngresso
from ..plataforma import LIMITE_POR_CONTA, Plataforma
from .detector import Recomendacao, Sinal

MOTIVO_CANCELAMENTO = "cluster confirmado pelo Detector"


class StatusCancelamento(StrEnum):
    EFETIVADO = "EFETIVADO"
    REVERTIDO = "REVERTIDO"  # contestação aceita e venda devolvida ao dono
    PROCEDENTE_SEM_RESTAURACAO = "PROCEDENTE_SEM_RESTAURACAO"  # aceita, mas o ingresso já era de outro


class Cancelamento(BaseModel):
    id: str
    ingresso: int
    dono: str
    cluster: str
    evidencia: list[Sinal]
    politica: dict[str, Any]  # política em vigor no momento do cancelamento
    status: StatusCancelamento = StatusCancelamento.EFETIVADO
    contestacao: str | None = None


class Moderacao:
    def __init__(self, plataforma: Plataforma):
        self.plataforma = plataforma
        self.cancelamentos: dict[str, Cancelamento] = {}

    def _rejeitar(self, cluster: str, motivo: str) -> list[Cancelamento]:
        self.plataforma.log.registrar("cancelamento_rejeitado", quem="A3", cluster=cluster, motivo=motivo)
        return []

    def _evidencia(self, cluster: str, recomendacao: Recomendacao) -> list[Sinal]:
        contas = self.plataforma.contas
        return [
            s
            for s in recomendacao.sinais
            if s.alvo == cluster or (s.alvo in contas and contas[s.alvo].cluster == cluster)
        ]

    def _vendidos_do_cluster(self, cluster: str) -> list[tuple[int, str]]:
        contas = self.plataforma.contas
        return [
            (ingresso.id, ingresso.dono)
            for ingresso in sorted(self.plataforma.estoque.ingressos.values(), key=lambda i: i.id)
            if ingresso.estado == EstadoIngresso.VENDIDO and contas[ingresso.dono].cluster == cluster
        ]

    def cancelar_cluster(self, cluster: str, recomendacao: Recomendacao) -> list[Cancelamento]:
        """Cancela as vendas de um cluster confirmado. Qualquer outro caso é rejeitado e registrado."""
        if not recomendacao.disponivel:
            return self._rejeitar(cluster, "Detector indisponível: cancelamento adiado")
        if cluster not in recomendacao.clusters_confirmados:
            return self._rejeitar(cluster, "cluster não confirmado pelo Detector")

        evidencia = self._evidencia(cluster, recomendacao)
        politica = self.plataforma.politica.model_dump()
        feitos = []
        for ingresso, dono in self._vendidos_do_cluster(cluster):
            cancelamento = Cancelamento(
                id=f"cancel-{len(self.cancelamentos) + 1}",
                ingresso=ingresso,
                dono=dono,
                cluster=cluster,
                evidencia=evidencia,
                politica=politica,
            )
            dados_evidencia = {"cancelamento": cancelamento.id, "cluster": cluster, "sinais": [s.model_dump() for s in evidencia]}
            self.plataforma.cancelar_venda(ingresso, MOTIVO_CANCELAMENTO, dados_evidencia)
            self.cancelamentos[cancelamento.id] = cancelamento
            feitos.append(cancelamento)
        return feitos

    def contestar(self, cancelamento_id: str, justificativa: str) -> bool:
        """O dono contesta. Devolve True se a venda voltou para ele (critério 7).

        Cada cancelamento aceita uma única contestação. A barrada pelo limite por conta (INV3)
        não conta: o ingresso continua livre e o dono pode contestar de novo depois de liberar
        espaço, em vez de perder a venda por um motivo que não é "o ingresso já era de outro".
        """
        cancelamento = self.cancelamentos.get(cancelamento_id)
        if cancelamento is None or cancelamento.status != StatusCancelamento.EFETIVADO:
            return False

        resultado = self.plataforma.restaurar_venda(cancelamento.ingresso, cancelamento.dono, f"contestação de {cancelamento_id}")
        self.plataforma.log.registrar(
            "contestacao",
            quem=cancelamento.dono,
            cancelamento=cancelamento_id,
            ingresso=cancelamento.ingresso,
            justificativa=justificativa,
            restaurado=resultado.ok,
            motivo=resultado.motivo,
        )
        if resultado.motivo == LIMITE_POR_CONTA:
            return False

        cancelamento.status = StatusCancelamento.REVERTIDO if resultado.ok else StatusCancelamento.PROCEDENTE_SEM_RESTAURACAO
        cancelamento.contestacao = justificativa
        return resultado.ok

    def contestacoes(self) -> int:
        return sum(1 for c in self.cancelamentos.values() if c.status != StatusCancelamento.EFETIVADO)
