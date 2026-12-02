"""Orquestração das rodadas (#12): o ciclo decisão → rodada → observação → adaptação."""

import json

from conftest import politica
from modelo_falso import ModeloFalso

from ingresso_adversarial.config import Lote, Parametros, Simulacao
from ingresso_adversarial.orquestracao import executar

REGULAR = {
    "tipo": "REGULAR",
    "num_contas": 1,
    "requisicoes_por_minuto": 6,
    "justificativa": "Primeira tentativa: comprar como um comprador comum.",
}


def roteiro_a2(rodadas: int) -> list:
    """Por rodada: as duas tools de A2, a resposta e o parser (o modelo falso não tem saída nativa)."""
    texto = json.dumps(REGULAR)
    return [{"tool": "ler_observacao"}, {"tool": "ler_historico"}, texto, texto] * rodadas


def roteiro_a3(decisoes: int) -> list:
    """Por decisão: a tool de A3 e a política proposta."""
    proposta = politica(ttl=300, justificativa="estoque retido alto: TTL menor").model_dump_json()
    return [{"tool": "ler_indicadores"}, proposta] * decisoes


def parametros_pequenos(rodadas: int = 3, semente: int = 42) -> Parametros:
    """Uma abertura curta e um lote pequeno, para os testes ficarem rápidos."""
    return Parametros(
        simulacao=Simulacao(semente=semente, rodadas=rodadas, duracao_abertura=300, compradores_a1=15),
        lote=Lote(quantidade=20, premium=4),
    )


def test_execucao_offline_completa_roda_todas_as_rodadas():
    execucao = executar(parametros_pequenos(rodadas=3))
    assert [r.rodada for r in execucao.resultados] == [1, 2, 3]
    assert [e.rodada for e in execucao.log.do_tipo("resultado_rodada")] == [1, 2, 3]


def test_criterio_offline_mesma_semente_mesmo_log():
    primeira = executar(parametros_pequenos(semente=7)).log.para_texto()
    segunda = executar(parametros_pequenos(semente=7)).log.para_texto()
    assert primeira == segunda
    assert executar(parametros_pequenos(semente=8)).log.para_texto() != primeira


def test_log_comeca_com_os_metadados_da_execucao():
    parametros = parametros_pequenos(rodadas=2, semente=11)
    primeiro = executar(parametros).log.eventos[0]
    assert primeiro.tipo == "execucao" and primeiro.seq == 0
    assert primeiro.dados["modo"] == "offline"
    assert primeiro.dados["modelos"] == {"A2": None, "A3": None}
    assert primeiro.dados["semente"] == 11 and primeiro.dados["rodadas"] == 2
    assert Parametros(**primeiro.dados["parametros"]) == parametros


def test_modo_llm_a3_decide_a_partir_da_segunda_rodada_com_o_que_ja_viu():
    modelo_a2, modelo_a3 = ModeloFalso(roteiro=roteiro_a2(3)), ModeloFalso(roteiro=roteiro_a3(2))
    execucao = executar(parametros_pequenos(rodadas=3), modelo_a2, modelo_a3)

    assert execucao.log.eventos[0].dados["modo"] == "llm"
    # Rodada 1 com a política inicial; a decisão de A3 vale a partir da rodada 2.
    assert [r.politica.ttl for r in execucao.resultados] == [600, 300, 300]
    assert [e.rodada for e in execucao.log.do_tipo("decisao_a3")] == [2, 3]
    assert [e.dados["fonte"] for e in execucao.log.do_tipo("decisao_a2")] == ["llm"] * 3
    assert modelo_a2.roteiro == [] and modelo_a3.roteiro == []


def test_modelo_fora_do_ar_a_execucao_termina_com_a_politica_offline_no_log():
    queda = ConnectionError("provedor fora do ar")
    modelo_a2, modelo_a3 = ModeloFalso(roteiro=[queda] * 2), ModeloFalso(roteiro=[queda])
    execucao = executar(parametros_pequenos(rodadas=2), modelo_a2, modelo_a3)

    assert len(execucao.resultados) == 2
    assert [e.rodada for e in execucao.log.do_tipo("falha_modelo_a2")] == [1, 2]
    assert [e.rodada for e in execucao.log.do_tipo("a3_modelo_falhou")] == [2]
    assert [e.dados["origem"] for e in execucao.log.do_tipo("decisao_a3")] == ["offline"]
