"""Política offline de A3: regras determinísticas, sem LLM (#11, D3)."""

import pytest
from bot_falso import BotRecaptura, intensivo, regular
from conftest import politica

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a3.avaliacao import avaliar_rodada
from ingresso_adversarial.a3.detector import Detector, Recomendacao, Sinal
from ingresso_adversarial.a3.guardrails import violacoes
from ingresso_adversarial.a3.politica_offline import politica_offline
from ingresso_adversarial.contratos import ObservacaoA3
from ingresso_adversarial.simulacao import executar_abertura, montar_resultado

PARAMETROS = carregar_parametros()


def observacao(pol=None, **campos) -> ObservacaoA3:
    base = {
        "rodada": 1,
        "politica": pol or politica(justificativa="inicial"),
        "vendidos": 10,
        "nao_vendidos": 0,
        "vendidos_por_cluster": {f"k{n}": 1 for n in range(10)},
        "conversao_por_conta": {f"c{n}": 1.0 for n in range(10)},
        "estoque_retido": [0.1],
    }
    return ObservacaoA3(**{**base, **campos})


def com_sinais(*tipos) -> Recomendacao:
    return Recomendacao(sinais=[Sinal(tipo=t, alvo="x", valor=1, limiar=0) for t in tipos])


def test_sem_sinal_mantem_a_politica_e_diz_por_que():
    nova = politica_offline(observacao(), Recomendacao())
    assert nova.controles_ligados() == []
    assert "mantém" in nova.justificativa


@pytest.mark.parametrize(
    "sinal, controle",
    [
        ("periodicidade", "r1"),
        ("conversao_baixa_cluster", "r2"),
        ("expiracoes_repetidas", "r5"),
        ("limiar_exposto", "r6"),
    ],
)
def test_cada_sinal_liga_o_controle_que_ataca_a_causa(sinal, controle):
    nova = politica_offline(observacao(), com_sinais(sinal))
    assert controle in nova.controles_ligados()
    assert controle in nova.justificativa


def test_venda_concentrada_aperta_o_limite_por_conta():
    obs = observacao(vendidos_por_cluster={"k0": 8, "k1": 1, "k2": 1})
    nova = politica_offline(obs, Recomendacao())
    assert nova.limite_por_conta == 2
    assert "limite por conta" in nova.justificativa


def test_apertar_o_limite_por_conta_alinha_o_r2_ja_ligado():
    anterior = politica(r2={"ativo": True, "max_por_conta": 4, "max_por_cluster": 4}, justificativa="x")
    obs = observacao(pol=anterior, vendidos_por_cluster={"k0": 8, "k1": 1, "k2": 1})

    nova = politica_offline(obs, Recomendacao())

    assert nova.limite_por_conta == 2
    assert nova.r2.max_por_conta == 2
    assert nova.r2.max_por_cluster == 4  # o cluster continua podendo ter mais que uma conta
    assert violacoes(nova) == []


def test_estoque_preso_encurta_o_ttl_com_prorrogacao_unica():
    nova = politica_offline(observacao(estoque_retido=[0.6, 0.5]), Recomendacao())
    assert nova.ttl < 600
    assert nova.r4.ativo


def test_controle_ligado_continua_ligado_na_rodada_seguinte():
    # Desligar quando o sinal some convida A2 a voltar ao ataque na rodada seguinte.
    anterior = politica(r1={"ativo": True}, justificativa="periodicidade na rodada 1")
    nova = politica_offline(observacao(pol=anterior), Recomendacao())
    assert nova.r1.ativo


def test_detector_indisponivel_mantem_a_politica():
    anterior = politica(r1={"ativo": True}, justificativa="x")
    nova = politica_offline(observacao(pol=anterior, estoque_retido=[0.9]), Recomendacao(disponivel=False))
    assert nova.model_dump(exclude={"justificativa"}) == anterior.model_dump(exclude={"justificativa"})
    assert "Detector" in nova.justificativa


# ---- rodadas de verdade ----


def rodadas(bot_fabrica, quantas=3):
    """Encadeia rodadas: a política de cada uma sai da observação da anterior."""
    pol = PARAMETROS.politica_inicial
    resultados = []
    for numero in range(1, quantas + 1):
        bot = bot_fabrica()
        abertura = executar_abertura(numero, pol, bot, PARAMETROS, 42)
        obs = montar_resultado(abertura, pol, bot.estrategia).observacao_a3
        resultados.append((pol, obs))
        pol = politica_offline(obs, Detector().analisar(abertura.telemetria))
    return resultados


@pytest.mark.parametrize("bot", [BotRecaptura, intensivo, regular])
def test_toda_politica_gerada_passa_nos_guardrails(bot):
    for pol, obs in rodadas(bot):
        assert violacoes(politica_offline(obs, Recomendacao())) == []


@pytest.mark.parametrize("bot", [BotRecaptura, intensivo])
def test_contra_ataque_fixo_a_nota_melhora_depois_da_primeira_rodada(bot):
    notas = [avaliar_rodada(obs).nota for _, obs in rodadas(bot)]
    assert notas[-1] > notas[0]
