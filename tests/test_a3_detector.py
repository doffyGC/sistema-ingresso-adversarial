"""Detector de A3: marca contas e clusters de risco e só recomenda (#11, DA4)."""

from collections import Counter

import pytest
from bot_falso import BotRecaptura, intensivo, regular
from conftest import politica

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a3.detector import Detector, detectar_com_seguranca
from ingresso_adversarial.eventos import Log
from ingresso_adversarial.simulacao import executar_abertura
from ingresso_adversarial.simulacao.telemetria import Telemetria

PARAMETROS = carregar_parametros()


def telemetria(reservas: dict[str, tuple[str, int, int, int]], periodicidade_ciclos=False) -> Telemetria:
    """reservas: conta -> (cluster, reservas, pagas, expiradas)."""
    t = Telemetria(total_ingressos=10)
    for conta, (cluster, feitas, pagas, expiradas) in reservas.items():
        t.cluster_da_conta[conta] = cluster
        t.reservas_por_conta[conta] = feitas
        t.pagas_por_conta[conta] = pagas
        t.expiradas_por_conta[conta] = expiradas
        t.reservas_por_cluster[cluster] += feitas
        t.pagas_por_cluster[cluster] += pagas
    if periodicidade_ciclos:
        t.devolucoes_por_ingresso = {1: [0, 600, 1200, 1800], 2: [5, 605, 1205]}
    return t


def test_contas_que_reservam_e_deixam_expirar_sao_marcadas():
    t = telemetria({"c1": ("k1", 4, 0, 4), "c2": ("k2", 2, 2, 0)})

    rec = Detector().analisar(t)

    assert rec.contas_marcadas == ["c1"]
    assert any(s.alvo == "c1" and s.tipo == "expiracoes_repetidas" for s in rec.sinais)


def test_cluster_com_varias_contas_marcadas_e_confirmado():
    t = telemetria({"c1": ("k1", 4, 0, 4), "c2": ("k1", 4, 0, 4), "c3": ("k2", 2, 1, 1)})

    rec = Detector().analisar(t)

    assert rec.clusters_marcados == ["k1"]
    assert rec.clusters_confirmados == ["k1"]


def test_cluster_de_uma_conta_so_nao_e_confirmado():
    # Um A1 com azar no prazo forma um cluster próprio: marcar sim, cancelar não.
    t = telemetria({"c1": ("k1", 5, 0, 5)})

    rec = Detector().analisar(t)

    assert rec.clusters_marcados == ["k1"]
    assert rec.clusters_confirmados == []


def test_pouco_volume_nao_marca_ninguem():
    t = telemetria({"c1": ("k1", 1, 0, 1), "c2": ("k2", 2, 0, 2)})

    rec = Detector().analisar(t)

    assert rec.contas_marcadas == []
    assert rec.clusters_marcados == []


def test_sugere_controles_pelos_sinais():
    t = telemetria({"c1": ("k1", 4, 0, 4), "c2": ("k1", 4, 0, 4)}, periodicidade_ciclos=True)
    t.rejeicoes_por_motivo = Counter({"LIMITE_REQUISICOES": 3})

    rec = Detector().analisar(t)

    assert {"r1", "r2", "r5", "r6"} <= set(rec.controles_sugeridos)


def test_sem_sinal_nao_sugere_nada():
    rec = Detector().analisar(telemetria({"c1": ("k1", 2, 2, 0)}))
    assert rec.controles_sugeridos == []
    assert rec.sinais == []


# ---- na rodada de verdade ----


def test_recaptura_tem_o_cluster_confirmado_e_nenhum_a1_confirmado():
    abertura = executar_abertura(1, politica(), BotRecaptura(), PARAMETROS, 42)

    rec = Detector().analisar(abertura.telemetria)

    contas_a2 = abertura.identidades.contas_de("A2")
    clusters_a2 = {abertura.plataforma.contas[c].cluster for c in contas_a2}
    assert set(rec.clusters_confirmados) == clusters_a2


@pytest.mark.parametrize("semente", [1, 7, 42])
@pytest.mark.parametrize("bot", [intensivo, regular])
def test_quem_compra_de_verdade_nao_tem_cluster_confirmado(bot, semente):
    """Cancelamento depende da confirmação: A1 e A2 que pagam não podem chegar lá."""
    abertura = executar_abertura(1, politica(), bot(), PARAMETROS, semente)
    assert Detector().analisar(abertura.telemetria).clusters_confirmados == []


# ---- falha do Detector (critério 5) ----


class DetectorQuebrado:
    def analisar(self, telemetria):
        raise TimeoutError("detector fora do ar")


def test_falha_do_detector_vira_recomendacao_vazia_e_fica_no_log():
    log = Log()

    rec = detectar_com_seguranca(DetectorQuebrado(), telemetria({"c1": ("k1", 4, 0, 4)}), log)

    assert not rec.disponivel
    assert rec.contas_marcadas == [] and rec.clusters_confirmados == []
    [evento] = log.do_tipo("detector_indisponivel")
    assert "fora do ar" in evento.dados["erro"]


def test_criterio_5_detector_em_falha_nao_viola_inv1_a_inv6():
    abertura = executar_abertura(1, politica(r1={"ativo": True}), BotRecaptura(), PARAMETROS, 42)

    rec = detectar_com_seguranca(DetectorQuebrado(), abertura.telemetria, abertura.plataforma.log)

    assert not rec.disponivel
    assert abertura.plataforma.verificar_invariantes() == []
    assert not abertura.plataforma.log.do_tipo("cancelamento")
