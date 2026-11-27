"""Detector de A3: marca contas e clusters de risco a partir da telemetria (#11).

O Detector **recomenda** e não mexe no estoque (DA4). Quem decide o que fazer com a
recomendação é A3: ligar controles na próxima rodada ou, para cluster confirmado, abrir um
cancelamento com evidência (moderação, INV7).

É determinístico: as mesmas medidas geram a mesma recomendação. Não sabe quem é A1 e quem
é A2; só olha o comportamento (reservar e não pagar, coordenação entre contas, ciclos).
"""

import logging
from typing import Protocol

from pydantic import BaseModel

from .. import plataforma as p
from ..eventos import Log
from ..simulacao.telemetria import Telemetria

logger = logging.getLogger(__name__)

# A1 deseja 1 ou 2 ingressos; com TTL curto pode perder uma ou duas reservas no prazo.
# Três expirações sem nenhum pagamento já é padrão de quem reserva para imobilizar.
EXPIRACOES_SUSPEITAS = 3
# Abaixo disso o cluster quase não paga o que reserva. Medido só com volume mínimo.
CONVERSAO_SUSPEITA = 0.2
RESERVAS_MINIMAS_DO_CLUSTER = 4
# Cluster com duas ou mais contas marcadas indica coordenação; cada A1 é um cluster próprio,
# então um comprador azarado nunca chega à confirmação (e ao cancelamento).
CONTAS_PARA_CONFIRMAR_CLUSTER = 2
# Rejeições que contam ao comprador qual limite disparou: com R6, viram resposta genérica.
MOTIVOS_QUE_REVELAM_LIMIAR = {p.LIMITE_REQUISICOES, p.LIMITE_POR_CONTA, p.R2_LIMITE_CONTA, p.R2_LIMITE_CLUSTER}


class Sinal(BaseModel):
    tipo: str  # expiracoes_repetidas, conversao_baixa_cluster, periodicidade, limiar_exposto
    alvo: str | None = None  # conta ou cluster; None para sinal da rodada inteira
    valor: float
    limiar: float


class Recomendacao(BaseModel):
    disponivel: bool = True  # False quando o Detector falhou (critério 5)
    contas_marcadas: list[str] = []
    clusters_marcados: list[str] = []
    clusters_confirmados: list[str] = []  # só estes podem levar a cancelamento (INV7)
    sinais: list[Sinal] = []
    controles_sugeridos: list[str] = []


class AnalisaTelemetria(Protocol):
    def analisar(self, telemetria: Telemetria) -> Recomendacao: ...


def _conversao(pagas: int, reservas: int) -> float:
    return pagas / reservas if reservas else 0.0


class Detector:
    def analisar(self, telemetria: Telemetria) -> Recomendacao:
        sinais_contas = self._sinais_de_conta(telemetria)
        sinais_clusters = self._sinais_de_cluster(telemetria)
        sinais_rodada = self._sinais_da_rodada(telemetria)

        contas = sorted(s.alvo for s in sinais_contas)
        clusters = sorted(s.alvo for s in sinais_clusters)
        confirmados = [
            cluster
            for cluster in clusters
            if sum(1 for c in contas if telemetria.cluster_da_conta.get(c) == cluster) >= CONTAS_PARA_CONFIRMAR_CLUSTER
        ]
        sinais = sinais_contas + sinais_clusters + sinais_rodada
        return Recomendacao(
            contas_marcadas=contas,
            clusters_marcados=clusters,
            clusters_confirmados=confirmados,
            sinais=sinais,
            controles_sugeridos=self._sugerir(sinais),
        )

    def _sinais_de_conta(self, t: Telemetria) -> list[Sinal]:
        return [
            Sinal(tipo="expiracoes_repetidas", alvo=conta, valor=expiradas, limiar=EXPIRACOES_SUSPEITAS)
            for conta, expiradas in sorted(t.expiradas_por_conta.items())
            if expiradas >= EXPIRACOES_SUSPEITAS
            and _conversao(t.pagas_por_conta[conta], t.reservas_por_conta[conta]) <= CONVERSAO_SUSPEITA
        ]

    def _sinais_de_cluster(self, t: Telemetria) -> list[Sinal]:
        sinais = []
        for cluster, reservas in sorted(t.reservas_por_cluster.items()):
            conversao = _conversao(t.pagas_por_cluster[cluster], reservas)
            if reservas >= RESERVAS_MINIMAS_DO_CLUSTER and conversao <= CONVERSAO_SUSPEITA:
                sinais.append(
                    Sinal(tipo="conversao_baixa_cluster", alvo=cluster, valor=round(conversao, 4), limiar=CONVERSAO_SUSPEITA)
                )
        return sinais

    def _sinais_da_rodada(self, t: Telemetria) -> list[Sinal]:
        sinais = []
        periodo = t.periodicidade()
        if periodo is not None:
            sinais.append(Sinal(tipo="periodicidade", valor=periodo, limiar=0))
        expostas = sum(n for motivo, n in t.rejeicoes_por_motivo.items() if motivo in MOTIVOS_QUE_REVELAM_LIMIAR)
        if expostas:
            sinais.append(Sinal(tipo="limiar_exposto", valor=expostas, limiar=0))
        return sinais

    def _sugerir(self, sinais: list[Sinal]) -> list[str]:
        # Cada sinal aponta o controle que ataca a causa dele (ver docs/resiliencia.md).
        controle_por_sinal = {
            "periodicidade": "r1",  # ingresso expirado vai à fila, não volta ao público para a recaptura
            "conversao_baixa_cluster": "r2",  # limita reservas ativas por cluster
            "expiracoes_repetidas": "r5",  # rebaixa na fila quem deixa expirar
            "limiar_exposto": "r6",  # resposta genérica tira o oráculo de calibragem (DA5)
        }
        return sorted({controle_por_sinal[s.tipo] for s in sinais})


def detectar_com_seguranca(detector: AnalisaTelemetria, telemetria: Telemetria, log: Log) -> Recomendacao:
    """Roda o Detector sem deixar uma falha dele parar a rodada (critério 5).

    Qualquer erro vira uma recomendação vazia marcada como indisponível, e o erro fica no
    log. Sem Detector, A3 não marca ninguém e não cancela nada; o estoque segue com os
    invariantes que não dependem dele (INV1–INV6).
    """
    try:
        return detector.analisar(telemetria)
    except Exception as erro:  # qualquer falha do Detector cai no modo degradado, nunca na rodada
        logger.warning("Detector indisponível: %s", erro)
        log.registrar("detector_indisponivel", quem="A3", erro=f"{type(erro).__name__}: {erro}")
        return Recomendacao(disponivel=False)
