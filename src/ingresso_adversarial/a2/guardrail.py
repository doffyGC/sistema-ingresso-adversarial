"""Guardrail determinístico das decisões de A2 (#10).

A saída do LLM não é confiável por construção: pode vir fora do schema, com um tipo que não
está no repertório, com parâmetros acima da infraestrutura ou incoerentes com o tipo. O
guardrail confere tudo isso **antes** de a estratégia chegar ao bot. Quem chama decide o que
fazer com a rejeição (o agente registra no log e usa a política offline).
"""

import json
from typing import Any

from pydantic import ValidationError

from ..contratos import EstrategiaA2
from .limiar import LimiarVisto
from .repertorio import LimitesA2, problemas_da_estrategia


def validar(
    saida: Any, limites: LimitesA2, limiar: LimiarVisto | None = None
) -> tuple[EstrategiaA2 | None, list[str]]:
    """Devolve (estratégia, []) se ela vale, ou (None, problemas) se foi rejeitada.

    Aceita a saída como veio do agente: um ``EstrategiaA2``, um dict ou um texto JSON.
    ``limiar`` é o limite de requisições que A2 já viu num 429, se viu: nenhum tipo opera acima dele.
    """
    if isinstance(saida, EstrategiaA2):
        estrategia = saida
    else:
        if isinstance(saida, str):
            try:
                saida = json.loads(saida)
            except json.JSONDecodeError:
                return None, ["a saída não é uma EstrategiaA2 nem um JSON"]
        if not isinstance(saida, dict):
            return None, [f"a saída não é uma EstrategiaA2 (veio {type(saida).__name__})"]
        try:
            estrategia = EstrategiaA2.model_validate(saida)
        except ValidationError as erro:
            # Inclui o tipo fora do repertório: TipoEstrategiaA2 é uma enumeração fechada.
            return None, [f"{'.'.join(map(str, falha['loc'])) or 'saida'}: {falha['msg']}" for falha in erro.errors()]

    problemas = problemas_da_estrategia(estrategia, limites, limiar)
    return (None, problemas) if problemas else (estrategia, [])
