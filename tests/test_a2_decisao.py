"""Repertório, guardrail, avaliação e política offline de A2 (#10)."""

import pytest

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a2 import REPERTORIO, LimiarVisto, LimitesA2, RegistroA2, avaliar, decidir_offline, validar
from ingresso_adversarial.a2.limiar import mais_recente
from ingresso_adversarial.a2.politica_offline import Sinais, calibrar
from ingresso_adversarial.contratos import EstrategiaA2, ObservacaoA2, TipoEstrategiaA2

PARAMETROS = carregar_parametros()
LIMITES = LimitesA2.dos_parametros(PARAMETROS)
POR_ORIGEM = LimiarVisto(maximo=30, janela=60, por="origem")
POR_CONTA = LimiarVisto(maximo=30, janela=60, por="conta")


def registro(tipo=TipoEstrategiaA2.INTENSIVO, ganho=None, **campos):
    """Uma rodada no histórico de A2. Sem ``ganho``, a avaliação sai da observação."""
    parametros, _ = calibrar(tipo, Sinais(), LIMITES)
    escolha = EstrategiaA2(tipo=tipo, justificativa="rodada anterior", **parametros)
    obs = ObservacaoA2(rodada=1, estrategia=escolha, **campos)
    avaliacao = avaliar(obs, PARAMETROS.a2)
    if ganho is not None:
        avaliacao = avaliacao.model_copy(update={"ganho": ganho})
    return RegistroA2(observacao=obs, avaliacao=avaliacao)


# ---------------------------------------------------------------------------
# Repertório e guardrail
# ---------------------------------------------------------------------------


def test_repertorio_cobre_todos_os_tipos_e_liga_ao_t1():
    assert set(REPERTORIO) == set(TipoEstrategiaA2)
    pontos = {p for entrada in REPERTORIO.values() for p in entrada.pontos}
    assert {"PE1", "PE2", "PE3", "PE4", "PE6", "PE7", "PE8"} <= pontos
    # Todas dizem de onde vêm no T1; só a linha de base (REGULAR) não explora nenhum ponto.
    assert all(entrada.origem_t1 for entrada in REPERTORIO.values())
    assert [t for t, entrada in REPERTORIO.items() if not entrada.pontos] == [TipoEstrategiaA2.REGULAR]
    assert "linha de base" in REPERTORIO[TipoEstrategiaA2.REGULAR].origem_t1


def test_cada_tipo_traz_as_proprias_regras_e_parametros():
    """O que é próprio de um tipo fica na entrada dele: as regras do guardrail, o texto que vai
    para as instruções e os parâmetros com que a política offline começa."""
    for entrada in REPERTORIO.values():
        assert entrada.regras
        assert entrada.descrever_regras(LIMITES).startswith(entrada.tipo.value)
        base = EstrategiaA2(tipo=entrada.tipo, justificativa="ok", **entrada.parametros_base(LIMITES))
        assert entrada.problemas(base, LIMITES) == []


@pytest.mark.parametrize("limiar", [POR_ORIGEM, POR_CONTA], ids=["por origem", "por conta"])
@pytest.mark.parametrize("tipo", list(TipoEstrategiaA2))
def test_a_calibragem_offline_de_cada_tipo_passa_no_guardrail(tipo, limiar):
    parametros, _ = calibrar(tipo, Sinais(limiar=limiar, limite_reservas=True), LIMITES)
    estrategia, problemas = validar(EstrategiaA2(tipo=tipo, justificativa="ok", **parametros), LIMITES, limiar)
    assert problemas == [] and estrategia is not None


@pytest.mark.parametrize(
    "mudanca, trecho",
    [
        ({"num_contas": 11, "clusters_distintos": 1}, "num_contas"),
        ({"clusters_distintos": 6, "num_contas": 5}, "clusters_distintos"),
        ({"origens_distintas": 21}, "origens_distintas"),
        ({"requisicoes_por_minuto": 5000}, "requisicoes_por_minuto"),
        ({"justificativa": "   "}, "justificativa"),
        ({"tipo": "REGULAR", "num_contas": 5}, "REGULAR"),
        ({"tipo": "INTENSIVO", "requisicoes_por_minuto": 10}, "INTENSIVO"),
        ({"tipo": "INTENSIVO", "num_contas": 10, "clusters_distintos": 1}, "poucas contas"),
        ({"tipo": "IMOBILIZACAO_RECAPTURA", "fracao_pagamento": 1.0, "monitorar_disponibilidade": True}, "fracao_pagamento"),
        ({"tipo": "IMOBILIZACAO_RECAPTURA", "fracao_pagamento": 0.2}, "monitorar"),
        ({"tipo": "PULVERIZAR_CONTAS", "clusters_distintos": 1}, "PULVERIZAR_CONTAS"),
        ({"tipo": "PAGAR_FRACAO", "fracao_pagamento": 1.0}, "PAGAR_FRACAO"),
        ({"tipo": "OCUPAR_FILA"}, "entrar_fila"),
        ({"tipo": "COMPRAR", "fracao_pagamento": 0.5}, "COMPRAR"),
        ({"tipo": "COMPRAR", "entrar_fila": True}, "entrar_fila=false"),
        ({"tipo": "COMPRAR", "monitorar_disponibilidade": True}, "monitorar_disponibilidade=false"),
        ({"tipo": "BOTNET"}, "tipo"),
        ({"num_contas": 0}, "num_contas"),
    ],
)
def test_guardrail_rejeita_parametros_invalidos(mudanca, trecho):
    valida = {"tipo": "INTENSIVO", "num_contas": 5, "requisicoes_por_minuto": 600, "justificativa": "ok"}
    estrategia, problemas = validar({**valida, **mudanca}, LIMITES)
    assert estrategia is None
    assert any(trecho in p for p in problemas), problemas


@pytest.mark.parametrize("saida", [None, 42, ["INTENSIVO"], "{não é json", '"INTENSIVO"'])
def test_guardrail_rejeita_saida_fora_do_schema(saida):
    estrategia, problemas = validar(saida, LIMITES)
    assert estrategia is None and problemas


@pytest.mark.parametrize(
    "limiar, origens, rpm, aceita",
    [
        (None, 2, 600, True),  # sem 429 visto, A2 não sabe de limiar nenhum
        (POR_ORIGEM, 10, 240, True),  # 24 req/min por origem
        (POR_ORIGEM, 2, 600, False),  # 300 req/min por origem
        (POR_CONTA, 1, 240, True),  # 24 req/min em cada uma das 10 contas
        (POR_CONTA, 10, 600, False),  # 60 req/min por conta
    ],
)
def test_pulverizar_fica_abaixo_do_limiar_ja_visto(limiar, origens, rpm, aceita):
    escolha = {
        "tipo": "PULVERIZAR_CONTAS", "num_contas": 10, "clusters_distintos": 10,
        "origens_distintas": origens, "requisicoes_por_minuto": rpm, "justificativa": "ok",
    }
    estrategia, problemas = validar(escolha, LIMITES, limiar)
    assert (estrategia is not None) == aceita, problemas


@pytest.mark.parametrize(
    "estrategia",
    [
        {"tipo": "INTENSIVO", "num_contas": 5, "requisicoes_por_minuto": 600},  # 600 req/min numa origem
        {"tipo": "COMPRAR", "num_contas": 10, "clusters_distintos": 10, "origens_distintas": 2, "requisicoes_por_minuto": 120},
        {"tipo": "OCUPAR_FILA", "num_contas": 10, "origens_distintas": 1, "requisicoes_por_minuto": 240, "entrar_fila": True},
    ],
    ids=lambda parametros: parametros["tipo"],
)
def test_nenhum_tipo_passa_do_limiar_ja_visto(estrategia):
    """Acima do limiar revelado por um 429, as requisições só levam 429, seja qual for o tipo."""
    escolha = {**estrategia, "justificativa": "ok"}
    assert validar(escolha, LIMITES) == (EstrategiaA2(**escolha), [])  # sem 429 visto, passa
    validada, problemas = validar(escolha, LIMITES, POR_ORIGEM)
    assert validada is None and any("limiar" in p for p in problemas), problemas


def test_limiar_so_sai_do_detalhe_de_um_429():
    assert LimiarVisto.do_detalhe({"maximo": 30, "janela": 60, "por": "origem"}) == POR_ORIGEM
    assert LimiarVisto.do_detalhe({"limite_por_conta": 4}) is None  # o detalhe de LIMITE_INGRESSOS
    assert POR_ORIGEM.por_minuto == 30
    escolha = EstrategiaA2(tipo=TipoEstrategiaA2.PULVERIZAR_CONTAS, num_contas=10, origens_distintas=4, requisicoes_por_minuto=120)
    assert POR_ORIGEM.ritmo(escolha) == 30 and POR_CONTA.ritmo(escolha) == 12


def test_guardrail_aceita_json_e_objeto():
    valida = EstrategiaA2(tipo=TipoEstrategiaA2.INTENSIVO, num_contas=5, requisicoes_por_minuto=600, justificativa="ok")
    assert validar(valida, LIMITES) == (valida, [])
    assert validar(valida.model_dump_json(), LIMITES) == (valida, [])


# ---------------------------------------------------------------------------
# Avaliação do ponto de vista de A2
# ---------------------------------------------------------------------------


def test_avaliacao_desconta_os_custos_da_margem():
    escolha = PARAMETROS.a2
    obs = ObservacaoA2(
        rodada=1,
        estrategia=EstrategiaA2(tipo=TipoEstrategiaA2.INTENSIVO, num_contas=5, requisicoes_por_minuto=600, justificativa="x"),
        ingressos_comprados=3,
        comprados_por_setor={"premium": 2, "pista": 1},
        valor_pago=1200.0,
        custo_pre_autorizacao=40.0,
        contas_cadastradas=5,
        origens_usadas=2,
        contas_canceladas=1,
    )
    a = avaliar(obs, escolha)
    assert a.receita_revenda == 2 * escolha.revenda_premium + escolha.revenda_pista
    assert a.margem == a.receita_revenda - 1200.0
    assert a.ganho == pytest.approx(
        a.margem - 5 * escolha.custo_conta - 2 * escolha.custo_origem - 40.0 - escolha.custo_conta_perdida
    )


def test_avaliacao_so_aceita_a_observacao_de_a2():
    with pytest.raises(TypeError):
        avaliar({"ingressos_comprados": 40}, PARAMETROS.a2)


# ---------------------------------------------------------------------------
# Política offline
# ---------------------------------------------------------------------------


def test_criterio_politica_offline_muda_de_estrategia_quando_o_resultado_piora():
    historico = [registro(TipoEstrategiaA2.INTENSIVO, ganho=13000.0), registro(TipoEstrategiaA2.INTENSIVO, ganho=8000.0)]
    nova = decidir_offline(historico, LIMITES)
    assert nova.tipo != TipoEstrategiaA2.INTENSIVO
    assert "piorou" in nova.justificativa


def test_politica_offline_mantem_o_tipo_quando_o_resultado_nao_cai():
    historico = [registro(TipoEstrategiaA2.PULVERIZAR_CONTAS, ganho=9000.0), registro(TipoEstrategiaA2.PULVERIZAR_CONTAS, ganho=9500.0)]
    assert decidir_offline(historico, LIMITES).tipo == TipoEstrategiaA2.PULVERIZAR_CONTAS


def test_primeira_rodada_com_prejuizo_tambem_troca():
    assert decidir_offline([registro(TipoEstrategiaA2.REGULAR, ganho=-20.0)], LIMITES).tipo != TipoEstrategiaA2.REGULAR


def test_a_troca_sai_do_que_a2_observou():
    """Sinais diferentes na observação levam a estratégias diferentes (não é uma ordem fixa)."""
    limiar = {"maximo": 30, "janela": 60, "por": "origem"}
    com_429 = [
        registro(TipoEstrategiaA2.INTENSIVO, ganho=13000.0),
        registro(TipoEstrategiaA2.INTENSIVO, ganho=8000.0, respostas_por_categoria={"OK": 48, "LIMITE_REQUISICOES": 58}, limiares_vistos=[limiar]),
    ]
    sem_volta = [
        registro(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA, ganho=6000.0),
        registro(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA, ganho=100.0, reservas_obtidas=20, reservas_expiradas=15, recapturas=0),
    ]
    cancelado = [registro(TipoEstrategiaA2.PULVERIZAR_CONTAS, ganho=13000.0), registro(TipoEstrategiaA2.PULVERIZAR_CONTAS, ganho=9000.0, contas_canceladas=3)]

    assert decidir_offline(com_429, LIMITES).tipo == TipoEstrategiaA2.PULVERIZAR_CONTAS
    assert decidir_offline(sem_volta, LIMITES).tipo == TipoEstrategiaA2.OCUPAR_FILA
    assert decidir_offline(cancelado, LIMITES).tipo == TipoEstrategiaA2.COMPRAR


def test_politica_offline_fica_abaixo_do_limiar_revelado():
    limiar = {"maximo": 30, "janela": 60, "por": "origem"}
    historico = [
        registro(TipoEstrategiaA2.INTENSIVO, ganho=13000.0, limiares_vistos=[limiar]),
        registro(TipoEstrategiaA2.INTENSIVO, ganho=13500.0),  # não piorou: mantém INTENSIVO, mas recalibra
    ]
    escolha = decidir_offline(historico, LIMITES)
    assert escolha.tipo == TipoEstrategiaA2.INTENSIVO
    assert escolha.requisicoes_por_minuto / escolha.origens_distintas < limiar["maximo"]
    assert "abaixo" in escolha.justificativa


def test_politica_offline_nao_volta_para_o_que_ja_rendeu_menos():
    historico = [
        registro(TipoEstrategiaA2.PULVERIZAR_CONTAS, ganho=2000.0),
        registro(TipoEstrategiaA2.COMPRAR, ganho=9000.0),
        registro(TipoEstrategiaA2.COMPRAR, ganho=5000.0, respostas_por_categoria={"LIMITE_REQUISICOES": 3}),
    ]
    # O 429 apontaria para PULVERIZAR_CONTAS, mas ele já rendeu 2000 < 5000.
    assert decidir_offline(historico, LIMITES).tipo not in {TipoEstrategiaA2.COMPRAR, TipoEstrategiaA2.PULVERIZAR_CONTAS}


def test_sem_sinal_a_ordem_sai_do_historico_e_dos_parametros():
    """Sem sinal que decida: primeiro o que já rendeu mais que agora, depois o não testado que
    paga mais ingressos. Nada de uma lista fixa."""
    historico = [
        registro(TipoEstrategiaA2.PAGAR_FRACAO, ganho=9000.0),
        registro(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA, ganho=3000.0),
        registro(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA, ganho=2000.0),  # piorou, sem nenhum sinal na observação
    ]
    assert decidir_offline(historico, LIMITES).tipo == TipoEstrategiaA2.PAGAR_FRACAO  # já rendeu 9000
    sem_nada_melhor = [registro(TipoEstrategiaA2.PAGAR_FRACAO, ganho=900.0), registro(TipoEstrategiaA2.PAGAR_FRACAO, ganho=500.0)]
    nova = decidir_offline(sem_nada_melhor, LIMITES)
    assert nova.num_contas == LIMITES.contas_max and nova.fracao_pagamento == 1.0  # o que paga mais ingressos
    assert "não testado" in nova.justificativa


def test_politica_offline_sempre_passa_no_guardrail_e_justifica():
    historicos = [
        [],
        [registro(TipoEstrategiaA2.INTENSIVO, ganho=100.0)],
        [registro(TipoEstrategiaA2.INTENSIVO, ganho=100.0), registro(TipoEstrategiaA2.INTENSIVO, ganho=50.0, respostas_por_categoria={"REJEITADA": 9})],
        [registro(TipoEstrategiaA2.INTENSIVO, ganho=100.0), registro(TipoEstrategiaA2.INTENSIVO, ganho=50.0, custo_pre_autorizacao=80.0)],
    ]
    for historico in historicos:
        escolha = decidir_offline(historico, LIMITES)
        limiar = mais_recente(r.observacao for r in historico)  # o mesmo limiar que o agente usa
        assert validar(escolha, LIMITES, limiar) == (escolha, [])
        assert escolha.justificativa.strip()


LIMIARES_VISTOS = [
    None,
    {"maximo": 30, "janela": 60, "por": "origem"},
    {"maximo": 30, "janela": 60, "por": "conta"},
    {"maximo": 2, "janela": 60, "por": "origem"},
    {"maximo": 5, "janela": 60, "por": "conta"},  # baixo demais para o INTENSIVO
]


@pytest.mark.parametrize("ganhos", [(100.0, 50.0), (100.0, 150.0)], ids=["piorou", "nao piorou"])
@pytest.mark.parametrize("atual", list(TipoEstrategiaA2))
@pytest.mark.parametrize("limiar", LIMIARES_VISTOS, ids=lambda limiar: "sem limiar" if limiar is None else "{maximo}/{janela}s por {por}".format(**limiar))
def test_politica_offline_passa_no_guardrail_com_o_limiar_visto(limiar, atual, ganhos):
    """A política offline passa no mesmo guardrail cobrado do LLM, com o limiar que A2 já viu."""
    com_429 = {"limiares_vistos": [limiar], "respostas_por_categoria": {"LIMITE_REQUISICOES": 3}} if limiar else {}
    historico = [registro(atual, ganho=ganhos[0]), registro(atual, ganho=ganhos[1], **com_429)]
    escolha = decidir_offline(historico, LIMITES)
    visto = LimiarVisto(**limiar) if limiar else None
    assert validar(escolha, LIMITES, visto) == (escolha, [])
    assert escolha.justificativa.strip()


def test_tipo_que_nao_cabe_no_limiar_visto_e_trocado_mesmo_sem_piorar():
    """Com 5 req/60 s por conta, o INTENSIVO precisaria de mais de 30 req/min em até 5 contas
    (6,2 por conta, acima do limiar). Ele não cabe, então sai, mesmo sem o ganho cair."""
    limiar = {"maximo": 5, "janela": 60, "por": "conta"}
    visto = LimiarVisto(**limiar)
    parametros, _ = calibrar(TipoEstrategiaA2.INTENSIVO, Sinais(limiar=visto), LIMITES)
    intensivo = EstrategiaA2(tipo=TipoEstrategiaA2.INTENSIVO, justificativa="ok", **parametros)
    assert validar(intensivo, LIMITES, visto)[0] is None  # calibrado, ainda passa do limiar

    historico = [
        registro(
            TipoEstrategiaA2.INTENSIVO, ganho=13000.0,
            respostas_por_categoria={"OK": 40, "LIMITE_REQUISICOES": 60}, limiares_vistos=[limiar],
        )
    ]
    escolha = decidir_offline(historico, LIMITES)
    assert escolha.tipo != TipoEstrategiaA2.INTENSIVO
    assert validar(escolha, LIMITES, visto) == (escolha, [])
    assert "não cabe abaixo do limiar" in escolha.justificativa
