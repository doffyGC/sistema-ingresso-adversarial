"""Avaliação da rodada do ponto de vista de A3 (#11): só com o que A3 enxerga."""

import pytest
from bot_falso import BotRecaptura, intensivo, regular
from conftest import politica

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a3.avaliacao import avaliar_rodada
from ingresso_adversarial.contratos import ObservacaoA3
from ingresso_adversarial.simulacao import executar_rodada

PARAMETROS = carregar_parametros()


def observacao(**campos) -> ObservacaoA3:
    base = {
        "rodada": 1,
        "politica": politica(),
        "vendidos": 10,
        "nao_vendidos": 0,
        "vendidos_por_cluster": {f"k{n}": 1 for n in range(10)},
        "conversao_por_conta": {f"c{n}": 1.0 for n in range(10)},
        "estoque_retido": [0.0, 0.0],
    }
    return ObservacaoA3(**{**base, **campos})


def test_rodada_ideal_tem_nota_maxima():
    avaliacao = avaliar_rodada(observacao())
    assert avaliacao.venda == avaliacao.justica == avaliacao.estoque_livre == avaliacao.atrito_baixo == 1.0
    assert avaliacao.nota == pytest.approx(1.0)


def test_lote_nao_vendido_baixa_a_venda():
    assert avaliar_rodada(observacao(vendidos=6, nao_vendidos=4)).venda == pytest.approx(0.6)


def test_cluster_acima_do_limite_anunciado_baixa_a_justica():
    # Um cluster com 8 ingressos passa 4 do limite anunciado (4 por pessoa): 4 de 10.
    obs = observacao(vendidos_por_cluster={"k0": 8, "k1": 1, "k2": 1})
    assert avaliar_rodada(obs).justica == pytest.approx(0.6)


def test_estoque_retido_baixa_o_estoque_livre():
    assert avaliar_rodada(observacao(estoque_retido=[0.5, 0.3])).estoque_livre == pytest.approx(0.6)


def test_desistencia_baixa_o_atrito():
    assert avaliar_rodada(observacao(desistencias=5)).atrito_baixo == pytest.approx(0.5)


def test_cada_controle_ligado_tem_custo():
    sem = avaliar_rodada(observacao())
    com = avaliar_rodada(observacao(politica=politica(r1={"ativo": True}, r3={"ativo": True})))
    assert com.custo_controles > sem.custo_controles == 0.0
    assert com.nota < sem.nota


def test_avaliacao_explica_cada_componente():
    resumo = avaliar_rodada(observacao(desistencias=5)).resumo()
    for trecho in ["venda", "justiça", "estoque", "atrito", "nota"]:
        assert trecho in resumo


# ---- rodadas de verdade ----


def rodada(bot, pol=None):
    return executar_rodada(1, pol or politica(), bot.estrategia, bot, PARAMETROS, 42).observacao_a3


def test_observacao_traz_vendidos_por_cluster_somando_os_vendidos():
    obs = rodada(regular())
    assert sum(obs.vendidos_por_cluster.values()) == obs.vendidos


def test_a2_intensivo_concentrado_e_menos_justo_que_a2_regular():
    assert avaliar_rodada(rodada(intensivo())).justica < avaliar_rodada(rodada(regular())).justica


def test_recaptura_prende_mais_estoque_que_a2_regular():
    assert avaliar_rodada(rodada(BotRecaptura())).estoque_livre < avaliar_rodada(rodada(regular())).estoque_livre
