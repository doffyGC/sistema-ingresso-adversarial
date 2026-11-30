"""Escolhe o modelo de linguagem dos agentes pelas variáveis de ambiente (D3).

Compartilhado por A2 (#10) e A3 (#11):

- com ``ANTHROPIC_API_KEY``: Claude (``MODELO_ANTHROPIC``, padrão ``claude-opus-5-5``);
- senão, com ``GROQ_API_KEY``: Groq (``MODELO_GROQ``, padrão ``openai/gpt-oss-120b``);
- sem chave: ``None``, e cada agente usa a sua política offline determinística.

O SDK de cada provedor só é importado quando a chave existe. Se a chave está definida mas
o SDK não está instalado, o agente avisa no log e fica offline em vez de quebrar a rodada.
"""

import logging
import os

from agno.models.base import Model

logger = logging.getLogger(__name__)

MODELO_ANTHROPIC_PADRAO = "claude-opus-5-5"
MODELO_GROQ_PADRAO = "openai/gpt-oss-120b"


def _anthropic() -> Model | None:
    try:
        from agno.models.anthropic import Claude
    except ImportError as erro:
        logger.warning("ANTHROPIC_API_KEY definida, mas o SDK anthropic não está instalado (%s); modo offline", erro)
        return None
    return Claude(id=os.environ.get("MODELO_ANTHROPIC", MODELO_ANTHROPIC_PADRAO))


def _groq() -> Model | None:
    try:
        from agno.models.groq import Groq
    except ImportError as erro:
        logger.warning("GROQ_API_KEY definida, mas o SDK groq não está instalado (%s); modo offline", erro)
        return None
    return Groq(id=os.environ.get("MODELO_GROQ", MODELO_GROQ_PADRAO))


def criar_modelo() -> Model | None:
    """Devolve o modelo configurado no ambiente, ou ``None`` para o modo offline."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return _anthropic()
    if os.environ.get("GROQ_API_KEY"):
        return _groq()
    return None
