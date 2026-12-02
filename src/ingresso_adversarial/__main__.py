"""Linha de comando: executa as rodadas e grava o log JSONL (#12).

Responsabilidades:
- Ler os argumentos e sobrepor rodadas e semente aos parâmetros de ``config/parametros.toml``.
- Escolher os modelos de A2 e A3 pelo modo (offline ou LLM).
- Gravar o log e resumir os indicadores de cada rodada no terminal.

Uso::

    uv run python -m ingresso_adversarial --rodadas 5 --semente 42 --modo offline
    uv run --env-file .env python -m ingresso_adversarial --modo llm
"""

import argparse
import sys
from pathlib import Path

from .config import Parametros, carregar_parametros
from .eventos import Log
from .modelos import criar_modelo
from .orquestracao import Execucao, executar

SEM_CHAVE = (
    "modo llm sem chave: defina ANTHROPIC_API_KEY ou GROQ_API_KEY "
    "(por exemplo, `uv run --env-file .env python -m ingresso_adversarial --modo llm`)"
)


def _argumentos(argv: list[str] | None, parametros: Parametros) -> argparse.Namespace:
    padrao = parametros.simulacao
    parser = argparse.ArgumentParser(
        prog="python -m ingresso_adversarial",
        description="Executa as rodadas adaptativas entre A2 (cambista) e A3 (plataforma).",
    )
    parser.add_argument("--rodadas", type=int, default=padrao.rodadas, help=f"padrão: {padrao.rodadas}")
    parser.add_argument("--semente", type=int, default=padrao.semente, help=f"padrão: {padrao.semente}")
    parser.add_argument(
        "--modo",
        choices=["offline", "llm"],
        default="offline",
        help="offline: políticas determinísticas, sem chave; llm: A2 e A3 decidem com o modelo",
    )
    parser.add_argument("--saida", type=Path, help="arquivo .jsonl (padrão: logs/execucao-s<semente>-<modo>.jsonl)")
    argumentos = parser.parse_args(argv)
    if argumentos.rodadas < 1:
        parser.error("--rodadas precisa ser pelo menos 1")
    return argumentos


def _parametros(parametros: Parametros, rodadas: int, semente: int) -> Parametros:
    simulacao = parametros.simulacao.model_copy(update={"rodadas": rodadas, "semente": semente})
    return parametros.model_copy(update={"simulacao": simulacao})


def _resumo(execucao: Execucao) -> str:
    linhas = ["rodada  ingressos A1  ingressos A2  ganho A2  controles de A3"]
    for r in execucao.resultados:
        i = r.indicadores
        controles = ", ".join(r.politica.controles_ligados()) or "nenhum"
        linhas.append(f"{r.rodada:>6}  {i.ingressos_a1:>12}  {i.ingressos_a2:>12}  {i.ganho_a2:>8.0f}  {controles}")
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    """Executa a linha de comando.

    Args:
        argv: Argumentos sem o nome do programa; ``None`` lê de ``sys.argv``.

    Returns:
        O código de saída: 0 em sucesso, 2 no modo LLM sem chave.
    """
    parametros = carregar_parametros()
    argumentos = _argumentos(argv, parametros)
    modelo_a2 = modelo_a3 = None
    if argumentos.modo == "llm":
        # Um modelo por agente: cada um guarda o próprio estado de cliente.
        modelo_a2, modelo_a3 = criar_modelo(), criar_modelo()
        if modelo_a2 is None:
            print(SEM_CHAVE, file=sys.stderr)
            return 2

    saida = argumentos.saida or Path("logs") / f"execucao-s{argumentos.semente}-{argumentos.modo}.jsonl"
    log = Log()
    try:
        execucao = executar(_parametros(parametros, argumentos.rodadas, argumentos.semente), modelo_a2, modelo_a3, log)
    finally:
        # Interrompida no meio, a execução ainda deixa no disco as rodadas já concluídas (e pagas).
        log.salvar(saida)
    print(_resumo(execucao))
    print(f"\nlog: {saida} ({len(log.eventos)} eventos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
