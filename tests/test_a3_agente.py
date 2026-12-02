"""Agente A3 com Agno: decide a política uma vez por rodada (#11, D1, D3)."""

import sys

from bot_falso import BotRecaptura
from conftest import politica
from modelo_falso import ModeloFalso

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a3.agente import AgenteA3
from ingresso_adversarial.a3.detector import Recomendacao, Sinal
from ingresso_adversarial.contratos import ObservacaoA3
from ingresso_adversarial.eventos import Log
from ingresso_adversarial.modelos import criar_modelo
from ingresso_adversarial.simulacao import executar_abertura, montar_resultado

PARAMETROS = carregar_parametros()
LER = {"tool": "ler_indicadores"}


def observacao(rodada=1, **campos) -> ObservacaoA3:
    base = {"rodada": rodada, "politica": politica(justificativa="inicial"), "vendidos": 8, "nao_vendidos": 2}
    return ObservacaoA3(**{**base, **campos})


def recomendacao() -> Recomendacao:
    return Recomendacao(
        clusters_marcados=["k1"],
        sinais=[Sinal(tipo="periodicidade", valor=600, limiar=0)],
        controles_sugeridos=["r1"],
    )


def resposta(**mudancas) -> str:
    return politica(**{"justificativa": "periodicidade: liga r1", **mudancas}).model_dump_json()


# ---- fumaça com modelo falso ----


def test_fumaca_o_agente_le_os_indicadores_e_devolve_a_politica():
    modelo = ModeloFalso(roteiro=[LER, resposta(r1={"ativo": True})])
    log = Log()

    nova = AgenteA3(modelo).decidir(observacao(), recomendacao(), log)

    assert nova.r1.ativo
    resultado_da_tool = [c for papel, c in modelo.recebidas[-1] if papel == "tool"]
    assert resultado_da_tool and "periodicidade" in resultado_da_tool[0] and "avaliacao" in resultado_da_tool[0]
    [decisao] = log.do_tipo("decisao_a3")
    assert decisao.dados["origem"] == "llm"
    assert decisao.dados["justificativa"] == "periodicidade: liga r1"


def test_politica_do_llm_fora_dos_limites_e_rejeitada():
    log = Log()
    obs = observacao()

    nova = AgenteA3(ModeloFalso(roteiro=[resposta(ttl=30)])).decidir(obs, recomendacao(), log)

    assert nova == obs.politica
    [rejeicao] = log.do_tipo("politica_rejeitada")
    assert rejeicao.dados["origem"] == "llm"


def test_texto_livre_do_llm_e_rejeitado():
    log = Log()
    obs = observacao()

    nova = AgenteA3(ModeloFalso(roteiro=["acho melhor ligar tudo"])).decidir(obs, recomendacao(), log)

    assert nova == obs.politica
    [rejeicao] = log.do_tipo("politica_rejeitada")
    assert "estruturada" in rejeicao.dados["violacoes"][0]


def test_falha_do_modelo_cai_na_politica_offline_e_fica_no_log():
    log = Log()

    nova = AgenteA3(ModeloFalso(roteiro=[ConnectionError("sem rede")])).decidir(observacao(), recomendacao(), log)

    assert nova.r1.ativo  # a política offline atende a periodicidade
    [falha] = log.do_tipo("a3_modelo_falhou")
    assert "sem rede" in falha.dados["erro"]
    assert log.do_tipo("decisao_a3")[0].dados["origem"] == "offline"


def test_sem_modelo_usa_a_politica_offline():
    log = Log()
    nova = AgenteA3(None).decidir(observacao(), recomendacao(), log)
    assert nova.r1.ativo
    assert log.do_tipo("decisao_a3")[0].dados["origem"] == "offline"


def test_memoria_a_segunda_rodada_ve_a_decisao_da_primeira():
    modelo = ModeloFalso(roteiro=[resposta(r1={"ativo": True}), resposta(r1={"ativo": True}, r6={"ativo": True})])
    agente = AgenteA3(modelo)

    agente.decidir(observacao(rodada=1), recomendacao(), Log())
    agente.decidir(observacao(rodada=2), recomendacao(), Log())

    historico = " ".join(conteudo for _, conteudo in modelo.recebidas[-1])
    assert "periodicidade: liga r1" in historico  # a resposta da rodada 1 voltou ao contexto


# ---- fim de rodada: Detector, moderação e observação completa ----


def test_fim_de_rodada_cancela_cluster_confirmado_e_completa_a_observacao():
    bot = BotRecaptura()
    pol = politica()
    abertura = executar_abertura(1, pol, bot, PARAMETROS, 42)
    obs = montar_resultado(abertura, pol, bot.estrategia).observacao_a3
    agente = AgenteA3(None)

    recomendacao_da_rodada = agente.analisar(abertura)
    moderacao = agente.moderar(abertura, recomendacao_da_rodada)
    completa = AgenteA3.completar_observacao(obs, recomendacao_da_rodada, moderacao)

    assert completa.contas_marcadas == recomendacao_da_rodada.contas_marcadas
    assert abertura.identidades.contas_de("A2") <= set(completa.contas_marcadas)
    assert completa.contestacoes == 0
    assert abertura.plataforma.verificar_invariantes() == []


# ---- escolha do provedor (D3) ----


def test_sem_chave_nao_ha_modelo(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert criar_modelo() is None


def test_chave_sem_o_sdk_instalado_avisa_e_fica_offline(monkeypatch, caplog):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "agno.models.anthropic", None)  # força o ImportError

    assert criar_modelo() is None
    assert "anthropic" in caplog.text
