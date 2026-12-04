"""Relatório (#13): leitura do log, tabela da 3.3 e comparação com o modelo estático."""

import pytest
from conftest import politica

from ingresso_adversarial.config import Lote, Parametros, Simulacao
from ingresso_adversarial.contratos import EstrategiaA2, Evento, TipoEstrategiaA2
from ingresso_adversarial.orquestracao import executar
from ingresso_adversarial.relatorio import jogo
from ingresso_adversarial.relatorio.jogo import (
    CONTROLAR,
    INTENSIVO,
    PERMITIR,
    REGULAR,
    acao_a2,
    acao_a3,
    aderencia,
    classificar,
    melhor_resposta_a2,
    melhor_resposta_a3,
)
from ingresso_adversarial.relatorio.leitura import separar_rodadas
from ingresso_adversarial.relatorio.tabela import COLUNAS, _celula, _mudancas_a3, adaptacao, tabela_markdown


@pytest.fixture(scope="module")
def eventos() -> list[Evento]:
    """O log de uma execução offline curta: 3 rodadas, abertura de 300 ticks, lote de 20."""
    parametros = Parametros(
        simulacao=Simulacao(semente=42, rodadas=3, duracao_abertura=300, compradores_a1=15),
        lote=Lote(quantidade=20, premium=4),
    )
    return executar(parametros).log.eventos


# ---- leitura ----


def test_leitura_junta_resultado_e_decisoes_de_cada_rodada(eventos):
    execucao = separar_rodadas(eventos)
    assert [r.numero for r in execucao.rodadas] == [1, 2, 3]
    assert execucao.metadados["semente"] == 42 and execucao.metadados["rodadas"] == 3
    assert not execucao.interrompida
    assert all(r.decisao_a2 is not None for r in execucao.rodadas)
    # A3 só decide depois de ver uma rodada: a 1 usa a política inicial.
    assert execucao.rodadas[0].decisao_a3 is None
    assert all(r.decisao_a3 is not None for r in execucao.rodadas[1:])


def test_rodada_sem_resultado_fica_de_fora_e_a_execucao_aparece_interrompida(eventos):
    cortado = [e for e in eventos if not (e.tipo == "resultado_rodada" and e.rodada == 3)]
    execucao = separar_rodadas(cortado)
    assert [r.numero for r in execucao.rodadas] == [1, 2]
    assert execucao.interrompida


def test_log_sem_o_evento_de_execucao_ainda_e_lido(eventos):
    execucao = separar_rodadas([e for e in eventos if e.tipo != "execucao"])
    assert execucao.metadados == {} and len(execucao.rodadas) == 3
    assert not execucao.interrompida


def test_falhas_dos_agentes_ficam_na_rodada_em_que_aconteceram(eventos):
    falha = Evento(seq=len(eventos), rodada=2, tick=0, tipo="falha_modelo_a2", quem="A2", dados={"erro": "429"})
    execucao = separar_rodadas([*eventos, falha])
    assert [f.tipo for f in execucao.rodadas[1].falhas] == ["falha_modelo_a2"]
    assert execucao.rodadas[0].falhas == [] and execucao.rodadas[2].falhas == []


# ---- comparação com o modelo estático (3.2) ----


@pytest.mark.parametrize("tipo", list(TipoEstrategiaA2))
def test_regular_e_so_comprar_ou_regular(tipo):
    estrategia = EstrategiaA2(tipo=tipo, num_contas=1, requisicoes_por_minuto=6)
    esperado = REGULAR if tipo in (TipoEstrategiaA2.REGULAR, TipoEstrategiaA2.COMPRAR) else INTENSIVO
    assert acao_a2(estrategia) == esperado


def test_permitir_e_so_a_politica_inicial():
    assert acao_a3(politica()) == PERMITIR
    assert acao_a3(politica(r1={"ativo": True})) == CONTROLAR
    assert acao_a3(politica(ttl=300)) == CONTROLAR
    assert acao_a3(politica(limite_por_conta=2)) == CONTROLAR
    assert acao_a3(politica(limite_requisicoes={"ativo": True})) == CONTROLAR


def test_melhores_respostas_da_matriz():
    assert melhor_resposta_a2(PERMITIR) == INTENSIVO  # 4 > 3
    assert melhor_resposta_a2(CONTROLAR) == REGULAR  # 2 > 1
    assert melhor_resposta_a3(REGULAR) == PERMITIR  # 3 > 1
    assert melhor_resposta_a3(INTENSIVO) == CONTROLAR  # 2 > 0
    # Sem equilíbrio em estratégias puras: nenhuma célula é melhor resposta para os dois.
    assert not any(
        melhor_resposta_a2(a3) == a2 and melhor_resposta_a3(a2) == a3 for a2, a3 in jogo.PAYOFFS
    )


def test_classificacao_compara_a_adaptacao_com_a_rodada_seguinte(eventos):
    execucao = separar_rodadas(eventos)
    classificacoes = classificar(execucao)
    assert [c.rodada for c in classificacoes] == [1, 2, 3]
    assert classificacoes[0].a3 == PERMITIR  # política inicial
    for atual, seguinte in zip(classificacoes, classificacoes[1:]):
        assert (atual.a2_seguinte, atual.a3_seguinte) == (seguinte.a2, seguinte.a3)
    assert classificacoes[-1].a2_seguiu is None and classificacoes[-1].a3_seguiu is None
    seguiu, total = aderencia(execucao)["A3"]
    assert total == 2 and 0 <= seguiu <= total


# ---- tabela da 3.3 ----


def test_tabela_tem_o_cabecalho_da_3_3_e_uma_linha_por_rodada(eventos):
    linhas = tabela_markdown(separar_rodadas(eventos)).strip().splitlines()
    assert linhas[0] == "| " + " | ".join(COLUNAS) + " |"
    assert len(linhas) == 2 + 3
    assert linhas[2].startswith("| **1** |")


def test_ultima_rodada_nao_tem_adaptacao(eventos):
    execucao = separar_rodadas(eventos)
    assert adaptacao(execucao.rodadas[-1], None) == "— (última rodada)"
    assert adaptacao(execucao.rodadas[0], execucao.rodadas[1]).startswith("**A2:**")


def test_adaptacao_de_a3_diz_o_que_ligou_desligou_e_apertou():
    antes = politica(r1={"ativo": True})
    depois = politica(r2={"ativo": True}, ttl=300)
    texto = _mudancas_a3(antes, depois)
    assert "liga R2" in texto and "desliga R1" in texto and "TTL 10 min → 5 min" in texto
    assert _mudancas_a3(antes, antes) == "mantém a política"


def test_barra_vertical_nao_quebra_a_tabela():
    assert _celula("a | b\nc") == "a \\| b c"
