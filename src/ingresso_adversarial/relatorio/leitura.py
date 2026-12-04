"""Leitura do log JSONL para o relatório (#13).

Responsabilidades:
- Ler qualquer log no formato do contrato (``Evento``, #8) e separar os eventos por rodada.
- Juntar, para cada rodada, o resultado (``resultado_rodada``), as decisões com justificativa
  (``decisao_a2`` e ``decisao_a3``) e as falhas ou rejeições dos agentes.
- Dizer se a execução foi interrompida: a primeira linha (``execucao``) promete N rodadas, e
  o log pode ter menos.

Só lê: não interpreta as rodadas. A tabela, a comparação com o modelo estático e os
gráficos usam o que sai daqui.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..contratos import Evento, ResultadoRodada
from ..eventos import ler_log

# Eventos que mostram que a decisão de um agente não foi a que ele propôs.
TIPOS_FALHA = ("falha_modelo_a2", "estrategia_rejeitada_a2", "a3_modelo_falhou", "politica_rejeitada")


@dataclass
class Rodada:
    """O que o log registrou de uma rodada."""

    numero: int
    resultado: ResultadoRodada
    # ``fonte``, ``substituiu``, ``estrategia`` e ``justificativa``.
    decisao_a2: dict[str, Any] | None = None
    # ``origem``, ``politica``, ``ligados`` e ``justificativa``. ``None`` na rodada 1, que usa
    # a política inicial, e quando o guardrail rejeitou a proposta de A3.
    decisao_a3: dict[str, Any] | None = None
    falhas: list[Evento] = field(default_factory=list)


@dataclass
class ExecucaoLida:
    """Um log inteiro, já separado por rodada."""

    # Dados do evento ``execucao`` (modo, modelos, semente, rodadas, parâmetros); vazio se o
    # log não tem esse evento.
    metadados: dict[str, Any]
    rodadas: list[Rodada]

    @property
    def interrompida(self) -> bool:
        """``True`` se o log tem menos rodadas completas do que a execução previa."""
        previstas = self.metadados.get("rodadas")
        return previstas is not None and len(self.rodadas) < previstas


def separar_rodadas(eventos: list[Evento]) -> ExecucaoLida:
    """Separa os eventos de um log por rodada.

    Uma rodada só entra se terminou, isto é, se tem o evento ``resultado_rodada``. As
    decisões e falhas de uma rodada interrompida no meio ficam de fora.

    Args:
        eventos: Eventos do log, na ordem em que foram registrados.

    Returns:
        Os metadados da execução e as rodadas completas, em ordem.
    """
    metadados: dict[str, Any] = {}
    decisoes_a2: dict[int, dict[str, Any]] = {}
    decisoes_a3: dict[int, dict[str, Any]] = {}
    falhas: dict[int, list[Evento]] = {}
    resultados: dict[int, ResultadoRodada] = {}

    for evento in eventos:
        if evento.tipo == "execucao":
            metadados = evento.dados
        elif evento.rodada is None:
            continue
        elif evento.tipo == "resultado_rodada":
            resultados[evento.rodada] = ResultadoRodada.model_validate(evento.dados)
        elif evento.tipo == "decisao_a2":
            decisoes_a2[evento.rodada] = evento.dados
        elif evento.tipo == "decisao_a3":
            decisoes_a3[evento.rodada] = evento.dados
        elif evento.tipo in TIPOS_FALHA:
            falhas.setdefault(evento.rodada, []).append(evento)

    rodadas = [
        Rodada(
            numero=numero,
            resultado=resultados[numero],
            decisao_a2=decisoes_a2.get(numero),
            decisao_a3=decisoes_a3.get(numero),
            falhas=falhas.get(numero, []),
        )
        for numero in sorted(resultados)
    ]
    return ExecucaoLida(metadados, rodadas)


def ler_execucao(arquivo: str | Path) -> ExecucaoLida:
    """Lê um log ``.jsonl`` e separa os eventos por rodada.

    Args:
        arquivo: Caminho do log gravado pela linha de comando (#12).

    Returns:
        Os metadados da execução e as rodadas completas, em ordem.
    """
    return separar_rodadas(ler_log(arquivo))
