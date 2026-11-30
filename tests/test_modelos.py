"""Escolha do provedor de LLM pelo ambiente (D3), do ponto de vista de A2.

Os testes de modelo ausente e de SDK faltando estão em ``test_a3_agente.py`` (PR #17).
"""

import pytest

from ingresso_adversarial.modelos import MODELO_ANTHROPIC_PADRAO, MODELO_GROQ_PADRAO, criar_modelo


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
