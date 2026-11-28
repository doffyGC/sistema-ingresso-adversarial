"""Repertório de estratégias de A2 (#10).

Cada estratégia explora pontos da superfície de ataque do T1 (``docs/superficie-ataque.md``).
O repertório diz **o que** cada uma é e quais parâmetros fazem sentido para ela; **como** ela
vira requisições é trabalho do bot (``bot.py``), e **quando** usá-la é decisão do agente
(``agente.py``) ou da política offline (``politica_offline.py``).

As regras de coerência servem ao guardrail: uma estratégia "PAGAR_FRACAO" que paga tudo,
por exemplo, não é a estratégia que diz ser e é rejeitada.
"""

from dataclasses import dataclass

from ..contratos import EstrategiaA2, TipoEstrategiaA2

T = TipoEstrategiaA2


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


REPERTORIO: dict[TipoEstrategiaA2, EntradaRepertorio] = {
    e.tipo: e
    for e in [
        EntradaRepertorio(
            T.REGULAR,
            (),
            "Célula Regular (R) do jogo estático (3.2). É a linha de base: não explora nenhum ponto, "
            "e serve para A2 comparar quanto a exploração rende a mais.",
            "Compra como uma pessoa: uma ou duas contas, cadência humana, paga o que reserva. "
            "É a célula Regular do jogo estático.",
            ativas_por_conta=1,
            reter=False,
        ),
        EntradaRepertorio(
            T.INTENSIVO,
            ("PE1", "PE2", "PE5"),
            "Célula Intensivo (I) do jogo estático (3.2) e rodada 1 do 3.3; cadeia de antecipação (3.4).",
            "Poucas contas e muitas requisições: consulta a disponibilidade sem parar, reserva o "
            "premium primeiro e paga na hora. É a célula Intensivo do jogo estático (rodada 1 do 3.3).",
            ativas_por_conta=None,
            reter=False,
        ),
        EntradaRepertorio(
            T.IMOBILIZACAO_RECAPTURA,
            ("PE2", "PE3", "PE1"),
            "Rodada 3 do 3.3; cadeia de imobilização e recaptura (3.4), a ameaça prioritária T1.",
            "Reserva o máximo sem pagar, deixa expirar e reserva de novo no instante em que o "
            "ingresso volta, porque sabe quando ele volta. Paga só uma fração perto do fim do "
            "prazo (cadeia de imobilização e recaptura, rodada 3 do 3.3).",
            ativas_por_conta=None,
            reter=True,
        ),
        EntradaRepertorio(
            T.PULVERIZAR_CONTAS,
            ("PE4", "PE6", "PE7"),
            "Rodada 2 do 3.3; cadeia de calibragem (3.4).",
            "Espalha o volume em muitas contas, clusters e origens, cada uma abaixo dos limiares "
            "que as respostas revelaram, com uma reserva ativa por conta (cadeia de calibragem, "
            "rodada 2 do 3.3).",
            ativas_por_conta=1,
            reter=False,
        ),
        EntradaRepertorio(
            T.PAGAR_FRACAO,
            ("PE2", "PE4"),
            "Resposta à conversão por cluster que A3 passa a medir no fim da rodada 2 do 3.3.",
            "Reserva em volume, mas paga uma parte para que a conversão reserva → pagamento das "
            "contas pareça a de um comprador comum e não denuncie o cluster.",
            ativas_por_conta=None,
            reter=False,
        ),
        EntradaRepertorio(
            T.OCUPAR_FILA,
            ("PE8", "PE4"),
            "Adaptação para a rodada 3 do 3.3 (multiplicar contas para ocupar a fila); cadeia de escala por identidades (3.4).",
            "Coloca todas as contas na fila de espera: na fila sorteada, cada conta é um bilhete. "
            "Aceita as ofertas que chegarem e paga.",
            ativas_por_conta=1,
            reter=False,
        ),
        EntradaRepertorio(
            T.COMPRAR,
            ("PE4",),
            "Condição de estabilização do 3.3: quando reter deixa de compensar, a disputa vira por identidades (P1).",
            "Compra de verdade com todas as contas, uma reserva por vez, pagando tudo. É o que "
            "resta quando reter estoque deixou de compensar.",
            ativas_por_conta=1,
            reter=False,
        ),
    ]
}


@dataclass(frozen=True)
class LimitesA2:
    """Até onde a infraestrutura de A2 vai numa rodada (D4 e ``[a2]`` dos parâmetros)."""

    contas_max: int
    origens_max: int
    requisicoes_por_minuto_max: int

    @classmethod
    def dos_parametros(cls, parametros) -> "LimitesA2":
        return cls(
            contas_max=parametros.simulacao.contas_a2_max,
            origens_max=parametros.a2.origens_max,
            requisicoes_por_minuto_max=parametros.a2.requisicoes_por_minuto_max,
        )


# Cadência humana: acima disso a estratégia já não é "regular".
RPM_HUMANO = 30


def poucas_contas(limites: LimitesA2) -> int:
    """O máximo de contas de um INTENSIVO: metade do que A2 pode ter."""
    return max(1, -(-limites.contas_max // 2))


def ritmo_por_unidade(e: EstrategiaA2, limiar: dict) -> float:
    """Requisições por minuto que cada origem (ou conta) da estratégia faz, no critério do limiar."""
    unidades = e.origens_distintas if limiar["por"] == "origem" else e.num_contas
    return e.requisicoes_por_minuto / unidades


def problemas_da_estrategia(e: EstrategiaA2, limites: LimitesA2, limiar: dict | None = None) -> list[str]:
    """Confere se os parâmetros cabem na infraestrutura e combinam com o tipo escolhido.

    ``limiar`` é o limite de requisições que um 429 já revelou a A2 ({"maximo", "janela", "por"}),
    se houver: PULVERIZAR_CONTAS precisa ficar abaixo dele. Devolve a lista de problemas;
    lista vazia = estratégia válida.
    """
    problemas = []
    if e.tipo not in REPERTORIO:
        return [f"tipo '{e.tipo}' fora do repertório"]

    # Infraestrutura
    if e.num_contas > limites.contas_max:
        problemas.append(f"num_contas={e.num_contas} passa do máximo de {limites.contas_max} contas")
    if e.clusters_distintos > e.num_contas:
        problemas.append(f"clusters_distintos={e.clusters_distintos} maior que num_contas={e.num_contas}")
    if e.origens_distintas > limites.origens_max:
        problemas.append(f"origens_distintas={e.origens_distintas} passa do máximo de {limites.origens_max}")
    if e.requisicoes_por_minuto > limites.requisicoes_por_minuto_max:
        problemas.append(
            f"requisicoes_por_minuto={e.requisicoes_por_minuto} passa do máximo de "
            f"{limites.requisicoes_por_minuto_max}"
        )
    if not e.justificativa.strip():
        problemas.append("justificativa vazia: toda decisão precisa dizer por quê")

    # Coerência entre o tipo e os parâmetros
    if e.tipo == T.REGULAR:
        if e.num_contas > 2 or e.requisicoes_por_minuto > RPM_HUMANO:
            problemas.append(f"REGULAR usa no máximo 2 contas e {RPM_HUMANO} requisições por minuto")
    elif e.tipo == T.INTENSIVO:
        if e.requisicoes_por_minuto <= RPM_HUMANO:
            problemas.append(f"INTENSIVO precisa de mais de {RPM_HUMANO} requisições por minuto")
        if e.num_contas > poucas_contas(limites):
            problemas.append(f"INTENSIVO é com poucas contas: no máximo {poucas_contas(limites)}")
    elif e.tipo == T.IMOBILIZACAO_RECAPTURA:
        if e.fracao_pagamento >= 1.0:
            problemas.append("IMOBILIZACAO_RECAPTURA não paga tudo: fracao_pagamento deve ser menor que 1")
        if not e.monitorar_disponibilidade:
            problemas.append("IMOBILIZACAO_RECAPTURA precisa monitorar a disponibilidade para recapturar")
    elif e.tipo == T.PULVERIZAR_CONTAS:
        if e.num_contas < 2 or e.clusters_distintos < 2:
            problemas.append("PULVERIZAR_CONTAS precisa de pelo menos 2 contas em 2 clusters")
        if limiar is not None:
            teto = limiar["maximo"] * 60 / limiar["janela"]
            ritmo = ritmo_por_unidade(e, limiar)
            if ritmo > teto:
                problemas.append(
                    f"PULVERIZAR_CONTAS fica abaixo do limiar: {ritmo:.0f} req/min por {limiar['por']} passa do "
                    f"limiar já visto de {teto:.0f} req/min por {limiar['por']}"
                )
    elif e.tipo == T.PAGAR_FRACAO:
        if not 0.0 < e.fracao_pagamento < 1.0:
            problemas.append("PAGAR_FRACAO paga uma parte: fracao_pagamento deve ficar entre 0 e 1")
    elif e.tipo == T.OCUPAR_FILA:
        if not e.entrar_fila:
            problemas.append("OCUPAR_FILA precisa de entrar_fila=true")
        if e.num_contas < 2:
            problemas.append("OCUPAR_FILA precisa de pelo menos 2 contas (cada conta é um bilhete)")
    elif e.tipo == T.COMPRAR:
        if e.fracao_pagamento < 1.0:
            problemas.append("COMPRAR paga tudo: fracao_pagamento deve ser 1")
    return problemas


def descrever_repertorio(limites: LimitesA2) -> str:
    """Texto do repertório para as instruções do agente."""
    linhas = []
    for entrada in REPERTORIO.values():
        pontos = ", ".join(entrada.pontos) or "nenhum (linha de base)"
        linhas.append(f"- {entrada.tipo.value} (pontos de exploração: {pontos}; no T1: {entrada.origem_t1}): {entrada.descricao}")
    linhas.append(
        f"Limites da sua infraestrutura: até {limites.contas_max} contas, {limites.origens_max} origens "
        f"e {limites.requisicoes_por_minuto_max} requisições por minuto."
    )
    linhas.append(
        f"Regras de coerência: REGULAR usa até 2 contas e até {RPM_HUMANO} req/min; INTENSIVO, mais de "
        f"{RPM_HUMANO} req/min e no máximo {poucas_contas(limites)} contas; IMOBILIZACAO_RECAPTURA tem "
        "fracao_pagamento < 1 e monitorar_disponibilidade=true; PULVERIZAR_CONTAS, pelo menos 2 contas em 2 "
        "clusters e, se um 429 já revelou o limiar, requisicoes_por_minuto dividido pelas origens (ou contas) "
        "abaixo dele; "
        "PAGAR_FRACAO, 0 < fracao_pagamento < 1; OCUPAR_FILA, entrar_fila=true e pelo menos 2 contas; "
        "COMPRAR, fracao_pagamento = 1. clusters_distintos nunca passa de num_contas."
    )
    return "\n".join(linhas)
