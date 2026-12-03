"""Tabela por rodada no formato da síntese da 3.3 (#13).

Responsabilidades:
- Descrever cada rodada nas cinco colunas de ``docs/modelo-dinamico.md``: ação de A2,
  resposta de A3, o que se torna observável, adaptação para a rodada seguinte e custo para A1.
- Montar a tabela em Markdown.

Cada célula sai do log, não de interpretação: a ação e a resposta vêm da estratégia e da
política que valeram na rodada; o observável, das observações de cada agente (o que cada
um de fato viu); a adaptação, do que mudou para a rodada seguinte; o custo para A1, dos
indicadores (a verdade da rodada, que os agentes não veem).
"""

from ..contratos import EstrategiaA2, PoliticaA3
from .leitura import ExecucaoLida, Rodada

COLUNAS = (
    "Rodada",
    "Ação do participante (A2)",
    "Resposta do sistema ou defensor (A3)",
    "O que se torna observável?",
    "Adaptação para a rodada seguinte",
    "Custo para A1",
)

NOMES_ESTRATEGIAS = {
    "REGULAR": "Regular",
    "INTENSIVO": "Intensivo",
    "IMOBILIZACAO_RECAPTURA": "Imobilização e recaptura",
    "PULVERIZAR_CONTAS": "Pulverizar contas",
    "PAGAR_FRACAO": "Pagar uma fração",
    "OCUPAR_FILA": "Ocupar a fila",
    "COMPRAR": "Comprar",
}

NOMES_CONTROLES = {
    "limite_requisicoes": "limite de requisições",
    "r1": "R1 devolução pela fila",
    "r2": "R2 limite de reservas ativas",
    "r3": "R3 pré-autorização",
    "r4": "R4 prorrogação única",
    "r5": "R5 rebaixamento na fila",
    "r6": "R6 mensagem genérica",
}

# Quantas categorias de resposta mostrar na célula do observável (as mais frequentes).
CATEGORIAS_NA_CELULA = 3


def _estrategia(estrategia: EstrategiaA2) -> str:
    texto = (
        f"{NOMES_ESTRATEGIAS.get(estrategia.tipo, estrategia.tipo)}: {estrategia.num_contas} conta(s), "
        f"{estrategia.clusters_distintos} cluster(s), {estrategia.origens_distintas} origem(ns), "
        f"{estrategia.requisicoes_por_minuto} req/min"
    )
    if estrategia.fracao_pagamento < 1:
        texto += f", paga {estrategia.fracao_pagamento:.0%}"
    if estrategia.monitorar_disponibilidade:
        texto += ", monitora a disponibilidade"
    if estrategia.entrar_fila:
        texto += ", entra na fila"
    return texto


def _controle(politica: PoliticaA3, nome: str) -> str:
    """Um controle ligado, com os parâmetros que importam para a análise."""
    if nome == "limite_requisicoes":
        limite = politica.limite_requisicoes
        return f"limite de {limite.maximo} req/{limite.janela} s por {limite.por}"
    if nome == "r1":
        return f"R1 devolução pela fila (oferta de {politica.r1.prazo_oferta} s)"
    if nome == "r2":
        r2 = politica.r2
        return f"R2 até {r2.max_por_conta} reserva(s) ativa(s) por conta e {r2.max_por_cluster} por cluster"
    if nome == "r3":
        return f"R3 pré-autorização ({politica.r3.custo:.0f})"
    if nome == "r4":
        return f"R4 prorrogação única (+{politica.r4.prorrogacao} s)"
    if nome == "r5":
        return f"R5 rebaixamento após {politica.r5.limiar_expiracoes} expirações"
    return NOMES_CONTROLES.get(nome, nome)


def _ttl(ttl: int) -> str:
    return f"{ttl // 60} min" if ttl % 60 == 0 else f"{ttl} s"


def _fonte_a2(rodada: Rodada) -> str:
    decisao = rodada.decisao_a2
    if decisao is None:
        return ""
    if decisao.get("substituiu"):
        return f" (offline, no lugar do LLM: {decisao['substituiu']})"
    return f" ({decisao.get('fonte', '?')})"


def _origem_a3(rodada: Rodada) -> str:
    if rodada.decisao_a3 is not None:
        return f" ({rodada.decisao_a3.get('origem', '?')})"
    return " (política inicial)" if rodada.numero == 1 else " (mantida)"


def acao_a2(rodada: Rodada) -> str:
    """A estratégia que o bot de A2 executou na rodada e quem a decidiu."""
    return _estrategia(rodada.resultado.estrategia) + _fonte_a2(rodada)


def resposta_a3(rodada: Rodada) -> str:
    """A política que valeu na rodada e a moderação que A3 fez no fim dela."""
    politica = rodada.resultado.politica
    ligados = politica.controles_ligados()
    controles = "; ".join(_controle(politica, nome) for nome in ligados) or "nenhum controle"
    texto = f"TTL {_ttl(politica.ttl)}, {politica.limite_por_conta} por conta; {controles}{_origem_a3(rodada)}"
    obs = rodada.resultado.observacao_a3
    if obs.contas_marcadas:
        texto += f". Marcou {len(obs.contas_marcadas)} conta(s)"
    if obs.contestacoes:
        texto += f", {obs.contestacoes} contestação(ões)"
    return texto


def _limiar(detalhe: dict) -> str:
    if "maximo" in detalhe:
        return f"{detalhe['maximo']} req/{detalhe.get('janela', '?')} s por {detalhe.get('por', '?')}"
    if "limite_por_conta" in detalhe:
        return f"{detalhe['limite_por_conta']} por conta"
    return ", ".join(f"{chave} {valor}" for chave, valor in detalhe.items())


def observavel(rodada: Rodada) -> str:
    """O que cada agente viu no fim da rodada: A2 pelas respostas, A3 pela telemetria."""
    o2 = rodada.resultado.observacao_a2
    o3 = rodada.resultado.observacao_a3

    categorias = sorted(o2.respostas_por_categoria.items(), key=lambda item: (-item[1], item[0]))
    respostas = ", ".join(f"{nome} {total}" for nome, total in categorias[:CATEGORIAS_NA_CELULA]) or "nenhuma"
    a2 = f"respostas: {respostas}"
    if o2.limiares_vistos:
        a2 += "; limiar exposto: " + ", ".join(_limiar(d) for d in o2.limiares_vistos)
    a2 += (
        f"; {o2.reservas_obtidas} reservas, {o2.reservas_expiradas} expiradas, {o2.recapturas} recapturas, "
        f"{o2.ingressos_comprados} comprados"
    )
    if o2.contas_canceladas:
        a2 += f", {o2.contas_canceladas} conta(s) cancelada(s)"

    retido = max(o3.estoque_retido, default=0.0)
    a3 = f"conversão {o3.conversao:.0%}, estoque retido até {retido:.0%}"
    if o3.periodicidade:
        a3 += f", devoluções a cada {o3.periodicidade} s"
    if o3.contas_marcadas:
        a3 += f", {len(o3.contas_marcadas)} conta(s) suspeita(s)"
    return f"**A2:** {a2}. **A3:** {a3}"


def _mudancas_a2(antes: EstrategiaA2, depois: EstrategiaA2) -> str:
    if antes.tipo != depois.tipo:
        texto = (
            f"troca {NOMES_ESTRATEGIAS.get(antes.tipo, antes.tipo)} por {NOMES_ESTRATEGIAS.get(depois.tipo, depois.tipo)}"
        )
    else:
        texto = f"mantém {NOMES_ESTRATEGIAS.get(antes.tipo, antes.tipo)}"
    campos = [
        ("num_contas", "contas"),
        ("clusters_distintos", "clusters"),
        ("origens_distintas", "origens"),
        ("requisicoes_por_minuto", "req/min"),
    ]
    numeros = [
        f"{nome} {getattr(antes, campo)} → {getattr(depois, campo)}"
        for campo, nome in campos
        if getattr(antes, campo) != getattr(depois, campo)
    ]
    if antes.fracao_pagamento != depois.fracao_pagamento:
        numeros.append(f"paga {antes.fracao_pagamento:.0%} → {depois.fracao_pagamento:.0%}")
    return texto + (f" ({', '.join(numeros)})" if numeros else "")


def _mudancas_a3(antes: PoliticaA3, depois: PoliticaA3) -> str:
    ligados_antes, ligados_depois = set(antes.controles_ligados()), set(depois.controles_ligados())
    mudancas = []
    ligou = [NOMES_CONTROLES.get(n, n) for n in depois.controles_ligados() if n not in ligados_antes]
    desligou = [NOMES_CONTROLES.get(n, n) for n in antes.controles_ligados() if n not in ligados_depois]
    if ligou:
        mudancas.append("liga " + ", ".join(ligou))
    if desligou:
        mudancas.append("desliga " + ", ".join(desligou))
    if antes.ttl != depois.ttl:
        mudancas.append(f"TTL {_ttl(antes.ttl)} → {_ttl(depois.ttl)}")
    if antes.limite_por_conta != depois.limite_por_conta:
        mudancas.append(f"limite por conta {antes.limite_por_conta} → {depois.limite_por_conta}")
    # Controles que continuaram ligados, mas com outros parâmetros.
    for nome in sorted(ligados_antes & ligados_depois):
        if _controle(antes, nome) != _controle(depois, nome):
            mudancas.append(f"ajusta {_controle(depois, nome)}")
    return ", ".join(mudancas) or "mantém a política"


def adaptacao(rodada: Rodada, seguinte: Rodada | None) -> str:
    """O que cada lado mudou da rodada para a seguinte (vazio na última)."""
    if seguinte is None:
        return "— (última rodada)"
    a2 = _mudancas_a2(rodada.resultado.estrategia, seguinte.resultado.estrategia)
    a3 = _mudancas_a3(rodada.resultado.politica, seguinte.resultado.politica)
    return f"**A2:** {a2}. **A3:** {a3}"


def custo_a1(rodada: Rodada) -> str:
    """O efeito da rodada sobre o comprador legítimo, pelos indicadores."""
    i = rodada.resultado.indicadores
    texto = (
        f"{i.ingressos_a1} ingressos ({i.premium_a1} premium), conversão {i.conversao_a1:.0%}, "
        f"{i.desistencia_a1} desistência(s), {i.falsos_positivos_a1} falso(s) positivo(s)"
    )
    if i.contestacoes:
        texto += f", {i.contestacoes} contestação(ões)"
    return texto


def linhas(execucao: ExecucaoLida) -> list[tuple[str, ...]]:
    """As células de cada rodada, na ordem de ``COLUNAS``."""
    rodadas = execucao.rodadas
    resultado = []
    for indice, rodada in enumerate(rodadas):
        seguinte = rodadas[indice + 1] if indice + 1 < len(rodadas) else None
        resultado.append(
            (
                f"**{rodada.numero}**",
                acao_a2(rodada),
                resposta_a3(rodada),
                observavel(rodada),
                adaptacao(rodada, seguinte),
                custo_a1(rodada),
            )
        )
    return resultado


def _celula(texto: str) -> str:
    # Uma barra vertical no texto (de uma justificativa, por exemplo) quebraria a tabela.
    return texto.replace("|", "\\|").replace("\n", " ")


def tabela_markdown(execucao: ExecucaoLida) -> str:
    """A tabela por rodada em Markdown, com o mesmo cabeçalho da síntese da 3.3."""
    cabecalho = "| " + " | ".join(COLUNAS) + " |"
    alinhamento = "|-:|" + "---|" * (len(COLUNAS) - 1)
    corpo = ["| " + " | ".join(_celula(c) for c in linha) + " |" for linha in linhas(execucao)]
    return "\n".join([cabecalho, alinhamento, *corpo]) + "\n"
