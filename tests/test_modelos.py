"""Escolha do provedor de LLM pelo ambiente (D3) e leitura do .env.

Cada teste usa um ambiente vazio e um .env temporário: o .env de verdade não é lido.
"""

import os

import pytest

from ingresso_adversarial import modelos


@pytest.fixture(autouse=True)
def ambiente_vazio(monkeypatch):
    monkeypatch.setattr(os, "environ", {})


def env(tmp_path, texto):
    arquivo = tmp_path / ".env"
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def test_sem_chave_e_offline(tmp_path):
    assert modelos.modelo_do_ambiente(tmp_path / "nao-existe") is None


def test_anthropic_tem_prioridade_quando_ha_as_duas_chaves(tmp_path):
    modelo = modelos.modelo_do_ambiente(env(tmp_path, "ANTHROPIC_API_KEY=a\nGROQ_API_KEY=g\n"))
    assert type(modelo).__name__ == "Claude" and modelo.id == modelos.MODELO_ANTHROPIC


def test_so_groq_usa_groq(tmp_path):
    modelo = modelos.modelo_do_ambiente(env(tmp_path, "ANTHROPIC_API_KEY=\nGROQ_API_KEY=g\n"))
    assert type(modelo).__name__ == "Groq" and modelo.id == modelos.MODELO_GROQ


def test_provedor_llm_forca_o_groq_com_as_duas_chaves(tmp_path):
    """O caso de quem tem as duas chaves, mas só o Groq tem crédito."""
    modelo = modelos.modelo_do_ambiente(env(tmp_path, "ANTHROPIC_API_KEY=a\nGROQ_API_KEY=g\nPROVEDOR_LLM=groq\n"))
    assert type(modelo).__name__ == "Groq"


def test_provedor_llm_offline_ignora_as_chaves(tmp_path):
    assert modelos.modelo_do_ambiente(env(tmp_path, "ANTHROPIC_API_KEY=a\nPROVEDOR_LLM=offline\n")) is None


@pytest.mark.parametrize("texto", ["PROVEDOR_LLM=openai\n", "PROVEDOR_LLM=groq\nANTHROPIC_API_KEY=a\n"])
def test_provedor_llm_invalido_ou_sem_chave_e_erro(tmp_path, texto):
    with pytest.raises(ValueError):
        modelos.modelo_do_ambiente(env(tmp_path, texto))


def test_env_aceita_comentarios_aspas_e_export(tmp_path):
    modelos.carregar_env(env(tmp_path, '# comentário\n\nexport GROQ_API_KEY="g-123"\nPROVEDOR_LLM = groq\nlixo\n'))
    lidas = {nome: valor for nome, valor in os.environ.items() if not nome.startswith("PYTEST_")}
    assert lidas == {"GROQ_API_KEY": "g-123", "PROVEDOR_LLM": "groq"}


def test_o_ambiente_vale_mais_que_o_env(tmp_path):
    os.environ["PROVEDOR_LLM"] = "offline"
    assert modelos.modelo_do_ambiente(env(tmp_path, "GROQ_API_KEY=g\nPROVEDOR_LLM=groq\n")) is None
