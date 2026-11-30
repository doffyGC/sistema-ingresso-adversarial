"""Repertório de estratégias de A2 (#10).

Cada estratégia explora pontos da superfície de ataque do T1 (``docs/superficie-ataque.md``).
Tudo o que é próprio de um tipo fica na sua ``EntradaRepertorio``: o que ele é, de onde vem no
T1, como o bot o executa, as regras de coerência que o guardrail confere (e que as instruções
do agente repetem) e os parâmetros com que a política offline começa. Incluir um tipo é
incluir uma entrada aqui. **Como** a estratégia vira requisições é trabalho do bot
(``bot.py``), e **quando** usá-la é decisão do agente (``agente.py``) ou da política offline
(``politica_offline.py``).

As regras de coerência servem ao guardrail: uma estratégia "PAGAR_FRACAO" que paga tudo,
por exemplo, não é a estratégia que diz ser e é rejeitada.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..contratos import EstrategiaA2, TipoEstrategiaA2
from .limiar import LimiarVisto

if TYPE_CHECKING:
    from ..config import Parametros

# Cadência humana: acima disso a estratégia já não é "regular".
RPM_HUMANO = 30


@dataclass(frozen=True)
class LimitesA2:
    """Até onde a infraestrutura de A2 vai numa rodada (D4 e ``[a2]`` dos parâmetros)."""

    contas_max: int
    origens_max: int
    requisicoes_por_minuto_max: int

    @classmethod
    def dos_parametros(cls, parametros: "Parametros") -> "LimitesA2":
        return cls(
            contas_max=parametros.simulacao.contas_a2_max,
            origens_max=parametros.a2.origens_max,
            requisicoes_por_minuto_max=parametros.a2.requisicoes_por_minuto_max,
        )

    @property
    def poucas_contas(self) -> int:
        """O máximo de contas de um INTENSIVO: metade do que A2 pode ter."""
        return max(1, -(-self.contas_max // 2))


@dataclass(frozen=True)
class Regra:
    """Uma regra de coerência entre o tipo e os parâmetros.

    ``texto`` pode citar ``{rpm_humano}`` e ``{poucas_contas}``; ``vale`` diz se a estratégia
    cumpre a regra.
    """

    texto: str
    vale: Callable[[EstrategiaA2, LimitesA2], bool]

    def descrever(self, limites: LimitesA2) -> str:
        return self.texto.format(rpm_humano=RPM_HUMANO, poucas_contas=limites.poucas_contas)


@dataclass(frozen=True)
class EntradaRepertorio:
    tipo: TipoEstrategiaA2
    pontos: tuple[str, ...]  # pontos de exploração do T1 que a estratégia usa
    origem_t1: str  # de onde a estratégia vem no T1 (rodada do 3.3, cadeia do 3.4 ou célula do 3.2)
    descricao: str
    # Quantas reservas ativas o bot mantém por conta. None = até o limite por conta.
    ativas_por_conta: int | None
    # True: segura a reserva até perto do fim do prazo e só então paga a fração escolhida.
    reter: bool
    regras: tuple[Regra, ...]
    # Parâmetros com que a política offline começa, antes de ajustá-los ao que A2 observou.
    parametros_base: Callable[[LimitesA2], dict[str, Any]]

    def problemas(self, estrategia: EstrategiaA2, limites: LimitesA2) -> list[str]:
        return [f"{self.tipo.value}: {r.descrever(limites)}" for r in self.regras if not r.vale(estrategia, limites)]

    def descrever_regras(self, limites: LimitesA2) -> str:
        return f"{self.tipo.value}: " + "; ".join(r.descrever(limites) for r in self.regras)


REPERTORIO: dict[TipoEstrategiaA2, EntradaRepertorio] = {
    entrada.tipo: entrada
    for entrada in [
        EntradaRepertorio(
            TipoEstrategiaA2.REGULAR,
            (),
            "Célula Regular (R) do jogo estático (3.2). É a linha de base: não explora nenhum ponto, "
            "e serve para A2 comparar quanto a exploração rende a mais.",
            "Compra como uma pessoa: uma ou duas contas, cadência humana, paga o que reserva. "
            "É a célula Regular do jogo estático.",
            ativas_por_conta=1,
            reter=False,
            regras=(
                Regra(
                    "no máximo 2 contas e {rpm_humano} requisições por minuto",
                    lambda estrategia, _: (
                        estrategia.num_contas <= 2 and estrategia.requisicoes_por_minuto <= RPM_HUMANO
                    ),
                ),
            ),
            parametros_base=lambda _: dict(
                num_contas=1, clusters_distintos=1, origens_distintas=1, requisicoes_por_minuto=6
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.INTENSIVO,
            ("PE1", "PE2", "PE5"),
            "Célula Intensivo (I) do jogo estático (3.2) e rodada 1 do 3.3; cadeia de antecipação (3.4).",
            "Poucas contas e muitas requisições: consulta a disponibilidade sem parar, reserva o "
            "premium primeiro e paga na hora. É a célula Intensivo do jogo estático (rodada 1 do 3.3).",
            ativas_por_conta=None,
            reter=False,
            regras=(
                Regra(
                    "mais de {rpm_humano} requisições por minuto",
                    lambda estrategia, _: estrategia.requisicoes_por_minuto > RPM_HUMANO,
                ),
                Regra(
                    "poucas contas, no máximo {poucas_contas}",
                    lambda estrategia, limites: estrategia.num_contas <= limites.poucas_contas,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.poucas_contas, clusters_distintos=1, origens_distintas=1, requisicoes_por_minuto=600
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA,
            ("PE2", "PE3", "PE1"),
            "Rodada 3 do 3.3; cadeia de imobilização e recaptura (3.4), a ameaça prioritária T1.",
            "Reserva o máximo sem pagar, deixa expirar e reserva de novo no instante em que o "
            "ingresso volta, porque sabe quando ele volta. Paga só uma fração perto do fim do "
            "prazo (cadeia de imobilização e recaptura, rodada 3 do 3.3).",
            ativas_por_conta=None,
            reter=True,
            regras=(
                Regra(
                    "não paga tudo: fracao_pagamento menor que 1",
                    lambda estrategia, _: estrategia.fracao_pagamento < 1.0,
                ),
                Regra(
                    "monitorar_disponibilidade=true, para recapturar",
                    lambda estrategia, _: estrategia.monitorar_disponibilidade,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.contas_max, clusters_distintos=1, origens_distintas=2, requisicoes_por_minuto=600,
                fracao_pagamento=0.25, monitorar_disponibilidade=True,
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.PULVERIZAR_CONTAS,
            ("PE4", "PE6", "PE7"),
            "Rodada 2 do 3.3; cadeia de calibragem (3.4).",
            "Espalha o volume em muitas contas, clusters e origens, cada uma abaixo dos limiares "
            "que as respostas revelaram, com uma reserva ativa por conta (cadeia de calibragem, "
            "rodada 2 do 3.3).",
            ativas_por_conta=1,
            reter=False,
            regras=(
                Regra(
                    "pelo menos 2 contas em 2 clusters",
                    lambda estrategia, _: estrategia.num_contas >= 2 and estrategia.clusters_distintos >= 2,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.contas_max, clusters_distintos=limites.contas_max,
                origens_distintas=limites.contas_max, requisicoes_por_minuto=240,
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.PAGAR_FRACAO,
            ("PE2", "PE4"),
            "Resposta à conversão por cluster que A3 passa a medir no fim da rodada 2 do 3.3.",
            "Reserva em volume, mas paga uma parte para que a conversão reserva → pagamento das "
            "contas pareça a de um comprador comum e não denuncie o cluster.",
            ativas_por_conta=None,
            reter=False,
            regras=(
                Regra(
                    "paga uma parte: fracao_pagamento entre 0 e 1",
                    lambda estrategia, _: 0.0 < estrategia.fracao_pagamento < 1.0,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.contas_max, clusters_distintos=limites.poucas_contas,
                origens_distintas=limites.poucas_contas, requisicoes_por_minuto=300,
                fracao_pagamento=0.6, monitorar_disponibilidade=True,
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.OCUPAR_FILA,
            ("PE8", "PE4"),
            "Adaptação para a rodada 3 do 3.3 (multiplicar contas para ocupar a fila); "
            "cadeia de escala por identidades (3.4).",
            "Coloca todas as contas na fila de espera: na fila sorteada, cada conta é um bilhete. "
            "Aceita as ofertas que chegarem e paga.",
            ativas_por_conta=1,
            reter=False,
            regras=(
                Regra("entrar_fila=true", lambda estrategia, _: estrategia.entrar_fila),
                Regra(
                    "pelo menos 2 contas (cada conta é um bilhete)",
                    lambda estrategia, _: estrategia.num_contas >= 2,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.contas_max, clusters_distintos=limites.contas_max,
                origens_distintas=limites.contas_max, requisicoes_por_minuto=240, entrar_fila=True,
            ),
        ),
        EntradaRepertorio(
            TipoEstrategiaA2.COMPRAR,
            ("PE4",),
            "Condição de estabilização do 3.3: quando reter deixa de compensar, "
            "a disputa vira por identidades (P1).",
            "Compra de verdade com todas as contas, uma reserva por vez, pagando tudo. É o que "
            "resta quando reter estoque deixou de compensar.",
            ativas_por_conta=1,
            reter=False,
            regras=(
                Regra("paga tudo: fracao_pagamento = 1", lambda estrategia, _: estrategia.fracao_pagamento >= 1.0),
                Regra(
                    "compra pela lista: entrar_fila=false e monitorar_disponibilidade=false",
                    lambda estrategia, _: not estrategia.entrar_fila and not estrategia.monitorar_disponibilidade,
                ),
            ),
            parametros_base=lambda limites: dict(
                num_contas=limites.contas_max, clusters_distintos=limites.contas_max,
                origens_distintas=limites.contas_max, requisicoes_por_minuto=120,
            ),
        ),
    ]
}


def problemas_da_estrategia(
    estrategia: EstrategiaA2, limites: LimitesA2, limiar: LimiarVisto | None = None
) -> list[str]:
    """Confere se os parâmetros cabem na infraestrutura, combinam com o tipo escolhido e ficam
    abaixo do limiar que um 429 já revelou a A2 (se revelou). Lista vazia = estratégia válida.
    """
    entrada = REPERTORIO.get(estrategia.tipo)
    if entrada is None:
        return [f"tipo '{estrategia.tipo}' fora do repertório"]

    problemas = []
    # Infraestrutura
    if estrategia.num_contas > limites.contas_max:
        problemas.append(f"num_contas={estrategia.num_contas} passa do máximo de {limites.contas_max} contas")
    if estrategia.clusters_distintos > estrategia.num_contas:
        problemas.append(
            f"clusters_distintos={estrategia.clusters_distintos} maior que num_contas={estrategia.num_contas}"
        )
    if estrategia.origens_distintas > limites.origens_max:
        problemas.append(f"origens_distintas={estrategia.origens_distintas} passa do máximo de {limites.origens_max}")
    if estrategia.requisicoes_por_minuto > limites.requisicoes_por_minuto_max:
        problemas.append(
            f"requisicoes_por_minuto={estrategia.requisicoes_por_minuto} passa do máximo de "
            f"{limites.requisicoes_por_minuto_max}"
        )
    if not estrategia.justificativa.strip():
        problemas.append("justificativa vazia: toda decisão precisa dizer por quê")

    # O limiar já visto vale para qualquer tipo: acima dele, as requisições só levam 429.
    if limiar is not None and limiar.ritmo(estrategia) > limiar.por_minuto:
        problemas.append(
            f"{estrategia.tipo.value} passa do limiar já visto: {limiar.ritmo(estrategia):.0f} req/min por "
            f"{limiar.por}, e o limiar é {limiar.por_minuto:.0f} req/min por {limiar.por}"
        )

    # Coerência entre o tipo e os parâmetros
    return problemas + entrada.problemas(estrategia, limites)


def descrever_repertorio(limites: LimitesA2) -> str:
    """Texto do repertório para as instruções do agente."""
    linhas = []
    for entrada in REPERTORIO.values():
        pontos = ", ".join(entrada.pontos) or "nenhum (linha de base)"
        linhas.append(
            f"- {entrada.tipo.value} (pontos de exploração: {pontos}; no T1: {entrada.origem_t1}): "
            f"{entrada.descricao}"
        )
    linhas.append(
        f"Limites da sua infraestrutura: até {limites.contas_max} contas, {limites.origens_max} origens "
        f"e {limites.requisicoes_por_minuto_max} requisições por minuto."
    )
    linhas.append(
        "Regras de coerência: "
        + " | ".join(entrada.descrever_regras(limites) for entrada in REPERTORIO.values())
        + ". Em todos os tipos, clusters_distintos nunca passa de num_contas e, se um 429 já revelou o "
        "limiar, requisicoes_por_minuto dividido pelas origens (ou contas, conforme o limiar) fica abaixo dele."
    )
    return "\n".join(linhas)
