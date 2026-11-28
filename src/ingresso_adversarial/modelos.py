"""Escolha do modelo de LLM pelo ambiente (D3).

Regra da D3: Anthropic se houver ``ANTHROPIC_API_KEY``; senão, Groq (``gpt-oss-120b``) se houver
``GROQ_API_KEY``; senão, nenhum, e os agentes usam a política offline determinística.

``PROVEDOR_LLM`` força a escolha quando a regra não serve, por exemplo quando há as duas chaves
mas só uma tem crédito: ``anthropic``, ``groq`` ou ``offline``. Vazio ou ``auto`` segue a D3.

As variáveis podem vir do ambiente ou do arquivo ``.env`` na raiz do projeto (veja
``.env.example``). O que já está definido no ambiente vale mais que o ``.env``.

A orquestração (#12) pode envolver o modelo devolvido aqui com espera e nova tentativa no
limite de requisições do provedor. Os agentes de A2 (#10) e A3 (#11) recebem o modelo pronto.
"""

import os
from pathlib import Path

MODELO_ANTHROPIC = "claude-opus-5-5"
MODELO_GROQ = "openai/gpt-oss-120b"
PROVEDORES = {"auto", "anthropic", "groq", "offline"}

# .env fica na raiz do projeto, três pastas acima deste arquivo (src/ingresso_adversarial/).
ARQUIVO_ENV = Path(__file__).parent.parent.parent / ".env"


def carregar_env(arquivo: Path = ARQUIVO_ENV) -> None:
    """Lê as linhas ``NOME=valor`` do ``.env`` para o ambiente, sem sobrescrever o que já existe."""
    arquivo = Path(arquivo)
    if not arquivo.exists():
        return
    for linha in arquivo.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, valor = linha.split("=", 1)
        nome = nome.removeprefix("export ").strip()
        valor = valor.strip().strip("'\"")
        if nome and nome not in os.environ:
            os.environ[nome] = valor


def provedor_escolhido() -> str:
    """O provedor que a D3 (ou ``PROVEDOR_LLM``) escolhe com as variáveis atuais."""
    pedido = (os.getenv("PROVEDOR_LLM") or "auto").strip().lower()
    if pedido not in PROVEDORES:
        raise ValueError(f"PROVEDOR_LLM='{pedido}' não existe; use um destes: {', '.join(sorted(PROVEDORES))}")
    tem = {"anthropic": bool(os.getenv("ANTHROPIC_API_KEY")), "groq": bool(os.getenv("GROQ_API_KEY"))}
    if pedido == "auto":
        return "anthropic" if tem["anthropic"] else "groq" if tem["groq"] else "offline"
    if pedido != "offline" and not tem[pedido]:
        raise ValueError(f"PROVEDOR_LLM={pedido}, mas a chave {pedido.upper()}_API_KEY está vazia")
    return pedido


def modelo_do_ambiente(arquivo_env: Path | None = ARQUIVO_ENV):
    """Devolve o modelo Agno do provedor escolhido, ou None para o modo offline.

    ``arquivo_env=None`` não lê nenhum ``.env`` (só o ambiente).
    """
    if arquivo_env is not None:
        carregar_env(arquivo_env)
    provedor = provedor_escolhido()
    if provedor == "anthropic":
        from agno.models.anthropic import Claude

        return Claude(id=MODELO_ANTHROPIC, max_tokens=16000)
    if provedor == "groq":
        from agno.models.groq import Groq

        return Groq(id=MODELO_GROQ)
    return None
