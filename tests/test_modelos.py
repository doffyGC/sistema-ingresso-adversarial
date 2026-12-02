"""Escolha do provedor de LLM pelo ambiente (D3), do ponto de vista de A2.

Os testes de modelo ausente e de SDK faltando estão em ``test_a3_agente.py`` (PR #17).
"""

import pytest
from agno.agent import Agent
from agno.exceptions import ModelRateLimitError
from agno.run.base import RunStatus

from ingresso_adversarial.modelos import (
    MODELO_ANTHROPIC_PADRAO,
    MODELO_GROQ_PADRAO,
    NOVAS_TENTATIVAS,
    com_novas_tentativas,
    criar_modelo,
)
from modelo_falso import ModeloFalso


def limite_estourado() -> ModelRateLimitError:
    return ModelRateLimitError(message="429 Too Many Requests", status_code=429)


@pytest.fixture(autouse=True)
def sem_chaves(monkeypatch):
    for nome in ["ANTHROPIC_API_KEY", "GROQ_API_KEY", "MODELO_ANTHROPIC", "MODELO_GROQ"]:
        monkeypatch.delenv(nome, raising=False)


def test_anthropic_tem_prioridade_quando_ha_as_duas_chaves(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("GROQ_API_KEY", "g")
    modelo = criar_modelo()
    assert type(modelo).__name__ == "Claude" and modelo.id == MODELO_ANTHROPIC_PADRAO


def test_so_groq_usa_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    modelo = criar_modelo()
    assert type(modelo).__name__ == "Groq" and modelo.id == MODELO_GROQ_PADRAO


def test_limite_de_requisicoes_espera_e_tenta_de_novo():
    modelo = com_novas_tentativas(ModeloFalso(roteiro=[limite_estourado(), "resposta"]), espera=0)
    execucao = Agent(model=modelo, telemetry=False).run("oi")
    assert execucao.content == "resposta"


@pytest.mark.parametrize("chave", ["ANTHROPIC_API_KEY", "GROQ_API_KEY"])
def test_modelo_do_ambiente_tenta_de_novo_no_limite(monkeypatch, chave):
    monkeypatch.setenv(chave, "x")
    assert criar_modelo().retries > 0


def test_esgotadas_as_tentativas_a_execucao_termina_em_erro():
    """É o sinal que A2 e A3 tratam: com erro, decidem pela política offline e registram."""
    roteiro = [limite_estourado() for _ in range(NOVAS_TENTATIVAS + 1)]
    modelo = com_novas_tentativas(ModeloFalso(roteiro=roteiro), espera=0)
    execucao = Agent(model=modelo, telemetry=False).run("oi")
    assert execucao.status == RunStatus.error and not modelo.roteiro
