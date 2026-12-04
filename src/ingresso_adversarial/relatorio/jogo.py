"""Comparação das rodadas com o modelo estratégico estático da 3.2 (#13).

Responsabilidades:
- Classificar cada rodada numa célula da matriz 2×2 de ``docs/modelo-estatico.md``.
- Dizer, para cada adaptação, se o agente seguiu a melhor resposta que o modelo previa.

Mapeamento das ações (aprovado na #13):

- A2 **Regular (R)**: ``REGULAR`` e ``COMPRAR``. **Intensivo (I)**: todos os outros tipos
  (``INTENSIVO``, ``IMOBILIZACAO_RECAPTURA``, ``PULVERIZAR_CONTAS``, ``PAGAR_FRACAO``,
  ``OCUPAR_FILA``): cada um escala automação, contas ou retenção de estoque.
- A3 **Permitir (P)**: a política inicial, sem controle ligado e sem TTL ou limite por conta
  mais apertados. **Controlar (C)**: qualquer controle ligado, ou TTL ou limite por conta
  menor que o inicial.

A melhor resposta é avaliada com o que o agente viu: A2 responde à política da rodada que
terminou, e A3 responde à estratégia de A2 dessa mesma rodada. As duas decisões da rodada
seguinte são simultâneas, como na orquestração (#12).
"""

from dataclasses import dataclass

from ..contratos import EstrategiaA2, PoliticaA3, TipoEstrategiaA2
from .leitura import ExecucaoLida

REGULAR, INTENSIVO = "R", "I"
PERMITIR, CONTROLAR = "P", "C"

NOMES_ACOES = {REGULAR: "Regular", INTENSIVO: "Intensivo", PERMITIR: "Permitir", CONTROLAR: "Controlar"}

# Payoffs ordinais (A2, A3) da matriz da 3.2.
PAYOFFS = {
    (REGULAR, PERMITIR): (3, 3),
    (REGULAR, CONTROLAR): (2, 1),
    (INTENSIVO, PERMITIR): (4, 0),
    (INTENSIVO, CONTROLAR): (1, 2),
}

TIPOS_REGULARES = {TipoEstrategiaA2.REGULAR, TipoEstrategiaA2.COMPRAR}

_INICIAL = PoliticaA3()


def acao_a2(estrategia: EstrategiaA2) -> str:
    """``R`` ou ``I``: a ação da matriz que a estratégia de A2 representa."""
    return REGULAR if estrategia.tipo in TIPOS_REGULARES else INTENSIVO


def acao_a3(politica: PoliticaA3) -> str:
    """``P`` ou ``C``: a ação da matriz que a política de A3 representa."""
    apertou = politica.ttl < _INICIAL.ttl or politica.limite_por_conta < _INICIAL.limite_por_conta
    return CONTROLAR if politica.controles_ligados() or apertou else PERMITIR


def melhor_resposta_a2(a3: str) -> str:
    """Contra Permitir, Intensivo (4 > 3); contra Controlar, Regular (2 > 1)."""
    return max((REGULAR, INTENSIVO), key=lambda a2: PAYOFFS[(a2, a3)][0])


def melhor_resposta_a3(a2: str) -> str:
    """Contra Regular, Permitir (3 > 1); contra Intensivo, Controlar (2 > 0)."""
    return max((PERMITIR, CONTROLAR), key=lambda a3: PAYOFFS[(a2, a3)][1])


@dataclass(frozen=True)
class Classificacao:
    """Uma rodada na matriz da 3.2 e a adaptação que veio dela."""

    rodada: int
    a2: str
    a3: str
    # A ação que cada agente escolheu na rodada seguinte, e a que o modelo previa.
    # ``None`` na última rodada.
    a2_seguinte: str | None = None
    a3_seguinte: str | None = None

    @property
    def celula(self) -> str:
        return f"({self.a2}, {self.a3})"

    @property
    def payoff(self) -> tuple[int, int]:
        return PAYOFFS[(self.a2, self.a3)]

    @property
    def previsto_a2(self) -> str:
        return melhor_resposta_a2(self.a3)

    @property
    def previsto_a3(self) -> str:
        return melhor_resposta_a3(self.a2)

    @property
    def a2_seguiu(self) -> bool | None:
        """Se A2 fez na rodada seguinte o que a matriz previa; ``None`` na última rodada."""
        return None if self.a2_seguinte is None else self.a2_seguinte == self.previsto_a2

    @property
    def a3_seguiu(self) -> bool | None:
        """Se A3 fez na rodada seguinte o que a matriz previa; ``None`` na última rodada."""
        return None if self.a3_seguinte is None else self.a3_seguinte == self.previsto_a3


def classificar(execucao: ExecucaoLida) -> list[Classificacao]:
    """Classifica cada rodada do log numa célula da matriz 2×2.

    Args:
        execucao: O log já lido.

    Returns:
        Uma classificação por rodada, na ordem das rodadas.
    """
    acoes = [(acao_a2(r.resultado.estrategia), acao_a3(r.resultado.politica)) for r in execucao.rodadas]
    resultado = []
    for indice, rodada in enumerate(execucao.rodadas):
        a2, a3 = acoes[indice]
        seguinte = acoes[indice + 1] if indice + 1 < len(acoes) else (None, None)
        resultado.append(Classificacao(rodada.numero, a2, a3, *seguinte))
    return resultado


def _seguiu(valor: bool | None) -> str:
    return "—" if valor is None else ("sim" if valor else "não")


def tabela_jogo_markdown(execucao: ExecucaoLida) -> str:
    """A célula de cada rodada, o payoff e se a adaptação seguiu a melhor resposta prevista."""
    linhas = [
        "| Rodada | Célula (A2, A3) | Payoff (A2, A3) | A2 previsto → feito | Seguiu? | A3 previsto → feito | Seguiu? |",
        "|-:|:-:|:-:|---|:-:|---|:-:|",
    ]
    for c in classificar(execucao):
        feito_a2 = NOMES_ACOES[c.a2_seguinte] if c.a2_seguinte else "—"
        feito_a3 = NOMES_ACOES[c.a3_seguinte] if c.a3_seguinte else "—"
        linhas.append(
            f"| {c.rodada} | **{c.celula}** | {c.payoff} | {NOMES_ACOES[c.previsto_a2]} → {feito_a2} | "
            f"{_seguiu(c.a2_seguiu)} | {NOMES_ACOES[c.previsto_a3]} → {feito_a3} | {_seguiu(c.a3_seguiu)} |"
        )
    return "\n".join(linhas) + "\n"


def aderencia(execucao: ExecucaoLida) -> dict[str, tuple[int, int]]:
    """Quantas adaptações seguiram a melhor resposta prevista, por agente: (seguiu, total)."""
    classificacoes = [c for c in classificar(execucao) if c.a2_seguinte is not None]
    return {
        "A2": (sum(1 for c in classificacoes if c.a2_seguiu), len(classificacoes)),
        "A3": (sum(1 for c in classificacoes if c.a3_seguiu), len(classificacoes)),
    }
