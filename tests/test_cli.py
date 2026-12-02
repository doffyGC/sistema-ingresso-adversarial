"""Linha de comando (#12): ``python -m ingresso_adversarial``."""

import pytest

from ingresso_adversarial.__main__ import main
from ingresso_adversarial.eventos import ler_log


@pytest.fixture(autouse=True)
def sem_chaves(monkeypatch):
    for nome in ["ANTHROPIC_API_KEY", "GROQ_API_KEY"]:
        monkeypatch.delenv(nome, raising=False)


def test_criterio_execucao_offline_completa_sem_chave(tmp_path):
    saida = tmp_path / "execucao.jsonl"
    assert main(["--rodadas", "2", "--semente", "7", "--modo", "offline", "--saida", str(saida)]) == 0

    eventos = ler_log(saida)
    assert eventos[0].tipo == "execucao"
    assert eventos[0].dados["semente"] == 7 and eventos[0].dados["rodadas"] == 2
    assert [e.rodada for e in eventos if e.tipo == "resultado_rodada"] == [1, 2]


def test_modo_llm_sem_chave_para_com_mensagem_em_vez_de_cair_no_offline(tmp_path, capsys):
    saida = tmp_path / "execucao.jsonl"
    assert main(["--modo", "llm", "--saida", str(saida)]) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err
    assert not saida.exists()


def test_parametros_sao_carregados_uma_vez_por_execucao(tmp_path, monkeypatch):
    from ingresso_adversarial import __main__ as cli

    chamadas = []
    original = cli.carregar_parametros
    monkeypatch.setattr(cli, "carregar_parametros", lambda: chamadas.append(1) or original())
    assert main(["--rodadas", "1", "--saida", str(tmp_path / "execucao.jsonl")]) == 0
    assert len(chamadas) == 1
