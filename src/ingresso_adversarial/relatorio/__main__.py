"""Linha de comando do relatório (#13): gera o Markdown e os gráficos a partir de um log.

Uso::

    uv run python -m ingresso_adversarial                               # grava logs/execucao-s42-offline.jsonl
    uv run python -m ingresso_adversarial.relatorio logs/execucao-s42-offline.jsonl

Grava ``relatorios/<nome do log>/relatorio.md`` e os PNGs em ``relatorios/<nome do log>/graficos/``.
"""

import argparse
import sys
from pathlib import Path

from .documento import gravar_relatorio
from .leitura import ler_execucao


def main(argv: list[str] | None = None) -> int:
    """Executa a linha de comando.

    Args:
        argv: Argumentos sem o nome do programa; ``None`` lê de ``sys.argv``.

    Returns:
        O código de saída: 0 em sucesso, 2 se o log não existe ou não tem rodada completa.
    """
    parser = argparse.ArgumentParser(
        prog="python -m ingresso_adversarial.relatorio",
        description="Gera o relatório Markdown e os gráficos de uma execução a partir do log JSONL.",
    )
    parser.add_argument("log", type=Path, help="arquivo .jsonl gravado por python -m ingresso_adversarial")
    parser.add_argument("--saida", type=Path, help="pasta do relatório (padrão: relatorios/<nome do log>)")
    argumentos = parser.parse_args(argv)

    if not argumentos.log.is_file():
        print(f"log não encontrado: {argumentos.log}", file=sys.stderr)
        return 2
    execucao = ler_execucao(argumentos.log)
    if not execucao.rodadas:
        print(f"o log não tem nenhuma rodada completa: {argumentos.log}", file=sys.stderr)
        return 2

    pasta = argumentos.saida or Path("relatorios") / argumentos.log.stem
    arquivo = gravar_relatorio(execucao, argumentos.log.as_posix(), pasta)
    print(f"relatório: {arquivo} ({len(execucao.rodadas)} rodadas)")
    if execucao.interrompida:
        print("aviso: a execução foi interrompida; o relatório cobre só as rodadas completas", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
