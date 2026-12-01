"""Guardrails de A3: a política proposta só vale se estiver dentro dos limites (#11)."""

import pytest
from conftest import politica

from ingresso_adversarial.a3.guardrails import aprovar_politica, violacoes
from ingresso_adversarial.eventos import Log

VIGENTE = politica(justificativa="estado inicial")


def proposta(**mudancas):
    return politica(**{"justificativa": "teste", **mudancas})


def test_politica_dentro_dos_limites_e_aprovada_e_registra_a_justificativa():
    log = Log()
    nova = proposta(ttl=300, r1={"ativo": True}, justificativa="conversão baixa no cluster X")

    aprovada = aprovar_politica(nova, VIGENTE, log)

    assert aprovada == nova
    [decisao] = log.do_tipo("decisao_a3")
    assert decisao.quem == "A3"
    assert decisao.dados["justificativa"] == "conversão baixa no cluster X"
    assert decisao.dados["ligados"] == ["r1"]
    assert not log.do_tipo("politica_rejeitada")


@pytest.mark.parametrize(
    "mudancas, trecho",
    [
        ({"ttl": 30}, "ttl"),  # A1 não teria tempo de pagar
        ({"ttl": 5000}, "ttl"),  # reserva maior que a abertura imobiliza o lote
        ({"limite_por_conta": 6}, "limite_por_conta"),  # acima do anunciado
        ({"limite_requisicoes": {"ativo": True, "maximo": 2, "janela": 60}}, "limite_requisicoes"),
        ({"r1": {"ativo": True, "prazo_oferta": 5}}, "r1"),
        ({"r2": {"ativo": True, "max_por_conta": 3, "max_por_cluster": 2}}, "r2"),
        ({"r3": {"ativo": True, "custo": 400.0}}, "r3"),
        ({"r4": {"ativo": True, "prorrogacao": 10}}, "r4"),
        ({"r5": {"ativo": True, "limiar_expiracoes": 1}}, "r5"),
        ({"justificativa": "  "}, "justificativa"),
    ],
)
def test_politica_fora_dos_limites_e_rejeitada_e_mantem_a_vigente(mudancas, trecho):
    log = Log()
    nova = proposta(**mudancas)

    aprovada = aprovar_politica(nova, VIGENTE, log)

    assert aprovada == VIGENTE
    [rejeicao] = log.do_tipo("politica_rejeitada")
    assert any(trecho in v for v in rejeicao.dados["violacoes"])
    assert rejeicao.dados["proposta"] == nova.model_dump()
    assert not log.do_tipo("decisao_a3")


def test_limite_de_controle_desligado_nao_e_conferido():
    # Parâmetro estranho num controle desligado não tem efeito no estoque.
    assert violacoes(proposta(r1={"ativo": False, "prazo_oferta": 5})) == []


def test_saida_malformada_do_llm_e_rejeitada_sem_derrubar_a_rodada():
    log = Log()

    aprovada = aprovar_politica({"ttl": 0, "justificativa": "x"}, VIGENTE, log)

    assert aprovada == VIGENTE
    [rejeicao] = log.do_tipo("politica_rejeitada")
    assert any("ttl" in v for v in rejeicao.dados["violacoes"])


def test_proposta_em_dicionario_valida_e_convertida():
    aprovada = aprovar_politica({"ttl": 300, "justificativa": "x"}, VIGENTE, Log())
    assert aprovada.ttl == 300
