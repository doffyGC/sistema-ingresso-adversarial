"""Agente A2 com Agno (#10): teste de fumaça com modelo falso, guardrail e registro da decisão.

O modelo falso segue um roteiro: cada passo é uma chamada ao modelo. Numa rodada, A2 lê a
observação e o histórico (dois passos de tool) e responde. Sem saída estruturada nativa (como o
Groq), um parser sem tools converte a resposta: mais um passo, com o mesmo texto.
"""

import json
from dataclasses import dataclass

import pytest
from conftest import politica
from modelo_falso import ModeloFalso

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a2 import AgenteA2, BotA2, Fonte, Substituicao
from ingresso_adversarial.contratos import EstrategiaA2, ObservacaoA2, TipoEstrategiaA2
from ingresso_adversarial.eventos import Log
from ingresso_adversarial.simulacao import executar_rodada

PARAMETROS = carregar_parametros()

PULVERIZAR = {
    "tipo": "PULVERIZAR_CONTAS",
    "num_contas": 8,
    "clusters_distintos": 8,
    "origens_distintas": 8,
    "requisicoes_por_minuto": 180,
    "justificativa": "O 429 apareceu com 30 req/min por origem; espalho em 8 origens abaixo disso.",
}


LER = [{"tool": "ler_observacao"}, {"tool": "ler_historico"}]


@dataclass
class ModeloFalsoNativo(ModeloFalso):
    """Como o Claude: saída estruturada nativa, sem parser."""

    supports_native_structured_outputs: bool = True


def rodada(saida, parser=True):
    """Os passos de uma rodada: as duas tools, a resposta e, sem saída nativa, o parser."""
    if isinstance(saida, Exception):
        return [*LER, saida]
    texto = saida if isinstance(saida, str) else json.dumps(saida, ensure_ascii=False)
    return [*LER, texto] + ([texto] if parser else [])


def pedido(modelo, numero):
    """O pedido (mensagem do usuário) da rodada ``numero``, como chegou ao modelo."""
    for mensagens in modelo.recebidas:
        for papel, texto in mensagens:
            if papel == "user" and f"Rodada {numero}." in texto:
                return texto
    raise AssertionError(f"o pedido da rodada {numero} não chegou ao modelo")


def observacao(rodada=1, **campos):
    estrategia = EstrategiaA2(tipo=TipoEstrategiaA2.INTENSIVO, num_contas=5, requisicoes_por_minuto=600, justificativa="x")
    return ObservacaoA2(rodada=rodada, estrategia=estrategia, **campos)


def eventos(log, tipo):
    return [e for e in log.eventos if e.tipo == tipo]


def test_fumaca_agente_com_modelo_falso():
    """O agente chama as tools, devolve uma EstrategiaA2 válida e registra a justificativa."""
    modelo = ModeloFalso(roteiro=rodada(PULVERIZAR))
    log = Log()
    a2 = AgenteA2(PARAMETROS, modelo=modelo, log=log)
    a2.observar(observacao(limiares_vistos=[{"maximo": 30, "janela": 60, "por": "origem"}]))

    estrategia = a2.decidir(2)

    assert a2.modo == "llm"
    assert estrategia == EstrategiaA2(**PULVERIZAR)
    assert modelo.roteiro == []  # as duas tools, a resposta e o parser
    # As tools devolveram a observação da rodada anterior.
    resultados = [texto for mensagens in modelo.recebidas for papel, texto in mensagens if papel == "tool"]
    assert any('"maximo": 30' in r for r in resultados)
    [decisao] = eventos(log, "decisao_a2")
    assert decisao.quem == "A2" and decisao.rodada == 2 and decisao.tick == 0
    assert decisao.dados["fonte"] == "llm" and decisao.dados["substituiu"] is None
    assert decisao.dados["justificativa"] == PULVERIZAR["justificativa"]


@pytest.mark.parametrize("classe, usa_parser", [(ModeloFalso, True), (ModeloFalsoNativo, False)], ids=["como o Groq", "como o Claude"])
def test_saida_estruturada_com_e_sem_suporte_nativo(classe, usa_parser):
    """O Groq recusa "modo JSON" junto com tools (erro 400 visto com a chave real). Sem saída
    estruturada nativa, o agente decide com as tools e um parser sem tools converte a resposta."""
    modelo = classe(roteiro=rodada(PULVERIZAR, parser=usa_parser))
    a2 = AgenteA2(PARAMETROS, modelo=modelo)
    assert (a2.agente.parser_model is not None) == usa_parser
    assert a2.decidir(1) == EstrategiaA2(**PULVERIZAR)
    assert a2.decisoes[-1].fonte == Fonte.LLM
    assert modelo.roteiro == []


def test_agente_lembra_das_rodadas_anteriores():
    """Memória entre rodadas: a decisão da rodada 1 aparece no contexto da rodada 2."""
    regular = {"tipo": "REGULAR", "num_contas": 1, "requisicoes_por_minuto": 6, "justificativa": "Começo devagar."}
    modelo = ModeloFalso(roteiro=rodada(regular) + rodada(PULVERIZAR))
    a2 = AgenteA2(PARAMETROS, modelo=modelo)
    a2.decidir(1)
    a2.observar(observacao())
    a2.decidir(2)

    contexto_da_rodada_2 = " ".join(texto for _, texto in modelo.recebidas[-2])  # a resposta da rodada 2
    assert "Começo devagar." in contexto_da_rodada_2
    assert "Rodada 1." in contexto_da_rodada_2 and "Rodada 2." in contexto_da_rodada_2


def test_historico_nao_reenvia_as_leituras_das_rodadas_anteriores():
    """Com as leituras de todas as rodadas no contexto, A2 passou do limite de tokens por minuto
    do Groq na rodada 5 (#23). Só as leituras da rodada atual vão ao contexto: ler_historico já
    resume as anteriores."""
    modelo = ModeloFalso(roteiro=rodada(PULVERIZAR) * 3)
    a2 = AgenteA2(PARAMETROS, modelo=modelo)
    for numero in (1, 2, 3):
        a2.decidir(numero)
        if numero < 3:
            a2.observar(observacao(rodada=numero))

    contexto_da_rodada_3 = modelo.recebidas[-2]  # a resposta, depois das duas tools
    observacao_lida, historico_lido = [texto for papel, texto in contexto_da_rodada_3 if papel == "tool"]

    assert json.loads(observacao_lida)["observacao"]["rodada"] == 2
    assert [r["rodada"] for r in json.loads(historico_lido)] == [1, 2]


@pytest.mark.parametrize(
    "saida, problema",
    [
        ({**PULVERIZAR, "num_contas": 50, "clusters_distintos": 50}, "num_contas"),
        ({**PULVERIZAR, "tipo": "NEGACAO_DE_SERVICO"}, "tipo"),
        ({**PULVERIZAR, "tipo": "COMPRAR", "fracao_pagamento": 0.2}, "COMPRAR"),
        ({**PULVERIZAR, "justificativa": ""}, "justificativa"),
        ("não sei o que fazer", "JSON"),
    ],
)
def test_guardrail_rejeita_registra_e_usa_a_politica_offline(saida, problema):
    log = Log()
    a2 = AgenteA2(PARAMETROS, modelo=ModeloFalso(roteiro=rodada(saida)), log=log)

    estrategia = a2.decidir(1)

    [rejeicao] = eventos(log, "estrategia_rejeitada_a2")
    assert any(problema in p for p in rejeicao.dados["problemas"])
    assert rejeicao.dados["saida"]  # a saída rejeitada fica no log para análise
    [decisao] = eventos(log, "decisao_a2")
    assert decisao.dados["fonte"] == "offline" and decisao.dados["substituiu"] == "guardrail"
    # No lugar, entra exatamente o que a política offline decidiria.
    assert estrategia == AgenteA2(PARAMETROS).decidir(1)
    assert decisao.dados["justificativa"]


def test_falha_do_modelo_cai_na_politica_offline():
    log = Log()
    a2 = AgenteA2(PARAMETROS, modelo=ModeloFalso(roteiro=rodada(RuntimeError("limite do provedor"))), log=log)
    estrategia = a2.decidir(1)
    assert estrategia == AgenteA2(PARAMETROS).decidir(1)
    assert len(eventos(log, "falha_modelo_a2")) == 1
    [decisao] = eventos(log, "decisao_a2")
    assert decisao.dados["substituiu"] == "falha_modelo"


def test_criterio_toda_decisao_registra_a_justificativa():
    """Modo offline em várias rodadas: cada decisão tem um evento com justificativa."""
    log = Log()
    a2 = AgenteA2(PARAMETROS, log=log)
    pol = [politica(), politica(limite_requisicoes={"ativo": True})]
    for numero, p in enumerate(pol, 1):
        estrategia = a2.decidir(numero)
        resultado = executar_rodada(numero, p, estrategia, BotA2(estrategia), PARAMETROS, 42, log)
        a2.observar(resultado.observacao_a2)
    decisoes = eventos(log, "decisao_a2")
    assert [d.rodada for d in decisoes] == [1, 2]
    assert all(d.dados["justificativa"].strip() for d in decisoes)
    assert all(d.dados["justificativa"] == d.dados["estrategia"]["justificativa"] for d in decisoes)
    assert not eventos(log, "estrategia_offline_fora_do_guardrail_a2")  # a offline também passou no guardrail


def test_criterio_a2_so_observa_a_observacao_a2():
    a2 = AgenteA2(PARAMETROS)
    estrategia = a2.decidir(1)
    resultado = executar_rodada(1, politica(), estrategia, BotA2(estrategia), PARAMETROS, 42)
    with pytest.raises(TypeError):
        a2.observar(resultado)  # o ResultadoRodada traz a verdade da rodada
    with pytest.raises(TypeError):
        a2.observar(resultado.indicadores)
    a2.observar(resultado.observacao_a2)

    # As tools só devolvem a ObservacaoA2 e a avaliação que A2 faz dela.
    lida = json.loads(a2.ler_observacao())
    assert set(lida) == {"observacao", "avaliacao"}
    assert ObservacaoA2.model_validate(lida["observacao"]) == resultado.observacao_a2
    campos_permitidos = set(ObservacaoA2.model_fields) | {"ganho"}
    for rodada in json.loads(a2.ler_historico()):
        assert set(rodada) <= campos_permitidos


def test_uma_decisao_por_rodada_e_em_ordem():
    a2 = AgenteA2(PARAMETROS)
    with pytest.raises(ValueError):
        a2.decidir(2)  # a primeira decisão é a da rodada 1
    a2.decidir(1)
    with pytest.raises(ValueError):
        a2.decidir(1)  # a mesma rodada de novo
    with pytest.raises(ValueError):
        a2.decidir(2)  # sem ter observado a rodada 1
    with pytest.raises(ValueError):
        a2.observar(observacao(rodada=2))  # decidiu a 1, recebeu a 2
    a2.observar(observacao(rodada=1))
    with pytest.raises(ValueError):
        a2.observar(observacao(rodada=1))  # a mesma observação duas vezes
    assert a2.decidir(2)


def test_llm_e_avisado_quando_a_decisao_dele_nao_foi_executada():
    """A memória do Agno guarda a resposta rejeitada; o aviso diz ao LLM o que de fato rodou."""
    invalida = {**PULVERIZAR, "num_contas": 50, "clusters_distintos": 50}
    modelo = ModeloFalso(roteiro=rodada(invalida) + rodada(PULVERIZAR))
    a2 = AgenteA2(PARAMETROS, modelo=modelo)
    executada = a2.decidir(1)
    a2.observar(observacao())
    a2.decidir(2)

    pedido_da_rodada_2 = pedido(modelo, 2)
    assert "NÃO foi executada" in pedido_da_rodada_2
    assert "num_contas=50" in pedido_da_rodada_2  # o problema apontado pelo guardrail
    assert executada.tipo.value in pedido_da_rodada_2  # e o que o bot executou no lugar


def test_rejeicao_vai_para_um_log_mesmo_sem_o_da_orquestracao():
    """Sem log da orquestração, o agente usa o próprio: a rejeição nunca fica só em memória."""
    a2 = AgenteA2(PARAMETROS, modelo=ModeloFalso(roteiro=rodada({**PULVERIZAR, "justificativa": ""})))
    a2.decidir(1)
    [decisao] = a2.decisoes
    assert decisao.substituiu == Substituicao.GUARDRAIL
    assert any("justificativa" in p for p in decisao.problemas)
    [rejeicao] = eventos(a2.log, "estrategia_rejeitada_a2")
    assert rejeicao.dados["problemas"] == decisao.problemas


def test_guardrail_do_agente_usa_o_limiar_que_a2_ja_viu():
    """PULVERIZAR_CONTAS acima do limiar revelado por um 429 não é pulverizar abaixo dele."""
    acima = {**PULVERIZAR, "origens_distintas": 2, "requisicoes_por_minuto": 600}  # 300 req/min por origem
    log = Log()
    a2 = AgenteA2(PARAMETROS, modelo=ModeloFalso(roteiro=rodada(acima)), log=log)
    a2.observar(observacao(limiares_vistos=[{"maximo": 30, "janela": 60, "por": "origem"}]))
    a2.decidir(2)
    [rejeicao] = eventos(log, "estrategia_rejeitada_a2")
    assert any("limiar" in p for p in rejeicao.dados["problemas"])


def test_estrategia_offline_tambem_passa_pelo_guardrail():
    """Com um limiar que nenhum tipo cumpre (1 requisição por hora por conta), a política
    offline não tem o que escolher; o bot a executa, mas o guardrail registra no log."""
    log = Log()
    a2 = AgenteA2(PARAMETROS, log=log)
    a2.decidir(1)
    a2.observar(observacao(limiares_vistos=[{"maximo": 1, "janela": 3600, "por": "conta"}]))
    a2.decidir(2)
    [evento] = eventos(log, "estrategia_offline_fora_do_guardrail_a2")
    assert evento.rodada == 2
    assert any("limiar" in p for p in evento.dados["problemas"])


def test_agente_nao_guarda_o_que_a2_nao_pode_saber():
    """Dos parâmetros da simulação, A2 fica só com a própria economia, os próprios limites e os
    preços anunciados. A política de A3 e a população A1 não chegam ao agente."""
    a2 = AgenteA2(PARAMETROS, modelo=ModeloFalso(roteiro=rodada(PULVERIZAR)))
    assert not any(isinstance(v, type(PARAMETROS)) for v in vars(a2).values())
    a2.decidir(1)
    papel, sistema = a2.agente.model.recebidas[0][0]
    assert papel == "system" and "Você é A2" in sistema
    for interno in ["politica_inicial", "populacao_a1", "ttl", "limite_requisicoes", "fracao_ansiosa"]:
        assert interno not in sistema


def test_sem_modelo_o_agente_e_offline_e_deterministico():
    primeiro, segundo = Log(), Log()
    for log in (primeiro, segundo):
        a2 = AgenteA2(PARAMETROS, log=log)
        for numero, p in enumerate([politica(), politica(limite_requisicoes={"ativo": True})], 1):
            estrategia = a2.decidir(numero)
            a2.observar(executar_rodada(numero, p, estrategia, BotA2(estrategia), PARAMETROS, 42, log).observacao_a2)
        assert a2.modo == "offline"
    assert primeiro.para_texto() == segundo.para_texto()
