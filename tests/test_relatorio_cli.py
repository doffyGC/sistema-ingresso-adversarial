"""Linha de comando do relatório (#13): ``python -m ingresso_adversarial.relatorio``."""

import pytest

from ingresso_adversarial.config import Lote, Parametros, Simulacao
from ingresso_adversarial.contratos import Evento
from ingresso_adversarial.eventos import Log
from ingresso_adversarial.orquestracao import executar
from ingresso_adversarial.relatorio.__main__ import main
from ingresso_adversarial.relatorio.graficos import GRAFICOS


@pytest.fixture(scope="module")
def log() -> Log:
    """O log de uma execução offline curta: 2 rodadas, abertura de 300 ticks, lote de 20."""
    parametros = Parametros(
        simulacao=Simulacao(semente=7, rodadas=2, duracao_abertura=300, compradores_a1=15),
        lote=Lote(quantidade=20, premium=4),
    )
    return executar(parametros).log


def gravar(log: Log, arquivo, eventos: list[Evento] | None = None):
    copia = Log()
    copia.eventos = list(log.eventos if eventos is None else eventos)
    copia.salvar(arquivo)
    return arquivo


def test_criterio_relatorio_gerado_por_comando_a_partir_do_log(tmp_path, log):
    arquivo = gravar(log, tmp_path / "execucao.jsonl")
    saida = tmp_path / "relatorio"
    assert main([str(arquivo), "--saida", str(saida)]) == 0

    texto = (saida / "relatorio.md").read_text(encoding="utf-8")
    for secao in [
        "## Indicadores por rodada",
        "## Ciclo ação → resposta → observação → adaptação",
        "## Comparação com o modelo estático (3.2)",
        "## Imobilização de estoque (ameaça T1)",
        "## Justificativas das decisões",
    ]:
        assert secao in texto
    assert "- **Semente:** 7" in texto
    for grafico in GRAFICOS:
        assert (saida / "graficos" / grafico.arquivo).stat().st_size > 0
        assert f"(graficos/{grafico.arquivo})" in texto


def test_criterio_analise_cita_a_justificativa_de_cada_decisao(tmp_path, log):
    arquivo = gravar(log, tmp_path / "execucao.jsonl")
    main([str(arquivo), "--saida", str(tmp_path / "relatorio")])
    texto = (tmp_path / "relatorio" / "relatorio.md").read_text(encoding="utf-8")
    for evento in log.do_tipo("decisao_a2") + log.do_tipo("decisao_a3"):
        justificativa = evento.dados["justificativa"].replace("|", "\\|")
        assert justificativa in texto


def test_saida_padrao_usa_o_nome_do_log(tmp_path, log, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gravar(log, tmp_path / "logs" / "execucao-s7-offline.jsonl")
    assert main(["logs/execucao-s7-offline.jsonl"]) == 0
    assert (tmp_path / "relatorios" / "execucao-s7-offline" / "relatorio.md").exists()


def test_log_interrompido_gera_o_relatorio_das_rodadas_completas_com_aviso(tmp_path, log, capsys):
    eventos = [e for e in log.eventos if not (e.tipo == "resultado_rodada" and e.rodada == 2)]
    arquivo = gravar(log, tmp_path / "execucao.jsonl", eventos)
    assert main([str(arquivo), "--saida", str(tmp_path / "relatorio")]) == 0
    assert "interrompida" in capsys.readouterr().err
    texto = (tmp_path / "relatorio" / "relatorio.md").read_text(encoding="utf-8")
    assert "**Execução interrompida:**" in texto and "1 completas de 2 previstas" in texto


def test_log_inexistente_ou_sem_rodada_completa_sai_com_erro(tmp_path, log, capsys):
    assert main([str(tmp_path / "nao-existe.jsonl")]) == 2
    assert "não encontrado" in capsys.readouterr().err

    so_metadados = gravar(log, tmp_path / "vazio.jsonl", log.eventos[:1])
    assert main([str(so_metadados), "--saida", str(tmp_path / "relatorio")]) == 2
    assert "nenhuma rodada completa" in capsys.readouterr().err
    assert not (tmp_path / "relatorio").exists()
