"""Guardrails determinísticos de A3 (#11).

Quem propõe a política pode errar (o LLM, sobretudo). Antes de a política chegar à
Plataforma, ela passa por aqui: se algum parâmetro sair dos limites, a proposta é rejeitada,
o motivo vai para o log e a política vigente continua valendo. Assim um erro de A3 nunca
deixa o estoque numa configuração que prejudique A1 por construção.

Tempo em ticks (1 tick = 1 segundo simulado).
"""

from typing import Any

from pydantic import ValidationError

from ..contratos import PoliticaA3
from ..eventos import Log

# Abaixo de 2 minutos, boa parte de A1 (pagar_min = 30 s, mediana bem maior) perde a reserva.
TTL_MINIMO = 120
# Acima da duração da abertura, uma reserva não paga prende o ingresso até o fim da venda.
TTL_MAXIMO = 1800
# O limite anunciado aos compradores é 4 por conta; A3 pode apertar, nunca afrouxar.
LIMITE_POR_CONTA_ANUNCIADO = 4
# Um A1 comum age a cada 5 ticks (cadência normal); o limite de requisições não pode barrá-lo.
TICKS_POR_REQUISICAO_A1 = 5
# Prazo para aceitar uma oferta da fila: abaixo de 30 s, A1 não vê a oferta a tempo.
PRAZO_OFERTA_MINIMO = 30
PRAZO_OFERTA_MAXIMO = 600
# Pré-autorização simulada: acima disso deixa de ser verificação e vira barreira de preço.
CUSTO_PRE_AUTORIZACAO_MAXIMO = 50.0
PRORROGACAO_MINIMA = 60
PRORROGACAO_MAXIMA = 600
# Uma única expiração acontece com A1 honesto ("prazo curto"); rebaixar já na primeira é punir A1.
LIMIAR_EXPIRACOES_MINIMO = 2


def _fora_da_faixa(nome: str, valor: float, minimo: float, maximo: float) -> list[str]:
    if minimo <= valor <= maximo:
        return []
    return [f"{nome}={valor} fora de [{minimo}, {maximo}]"]


def _violacoes_dos_controles(politica: PoliticaA3) -> list[str]:
    problemas = []
    limite = politica.limite_requisicoes
    if limite.ativo and limite.maximo * TICKS_POR_REQUISICAO_A1 < limite.janela:
        problemas.append(
            f"limite_requisicoes: {limite.maximo} por {limite.janela} ticks barra A1 "
            f"(mínimo de 1 a cada {TICKS_POR_REQUISICAO_A1} ticks)"
        )
    if politica.r1.ativo:
        problemas += _fora_da_faixa("r1.prazo_oferta", politica.r1.prazo_oferta, PRAZO_OFERTA_MINIMO, PRAZO_OFERTA_MAXIMO)
    r2 = politica.r2
    if r2.ativo and r2.max_por_cluster < r2.max_por_conta:
        problemas.append(f"r2: max_por_cluster={r2.max_por_cluster} menor que max_por_conta={r2.max_por_conta}")
    if r2.ativo and r2.max_por_conta > politica.limite_por_conta:
        problemas.append(f"r2: max_por_conta={r2.max_por_conta} maior que limite_por_conta={politica.limite_por_conta}")
    if politica.r3.ativo:
        problemas += _fora_da_faixa("r3.custo", politica.r3.custo, 0.0, CUSTO_PRE_AUTORIZACAO_MAXIMO)
    if politica.r4.ativo:
        problemas += _fora_da_faixa("r4.prorrogacao", politica.r4.prorrogacao, PRORROGACAO_MINIMA, PRORROGACAO_MAXIMA)
    if politica.r5.ativo and politica.r5.limiar_expiracoes < LIMIAR_EXPIRACOES_MINIMO:
        problemas.append(f"r5.limiar_expiracoes={politica.r5.limiar_expiracoes} abaixo de {LIMIAR_EXPIRACOES_MINIMO}")
    return problemas


def violacoes(politica: PoliticaA3) -> list[str]:
    """Lista o que impede a política de ser aplicada. Vazia = pode aplicar.

    Parâmetros de um controle desligado não são conferidos: não têm efeito no estoque.
    """
    problemas = _fora_da_faixa("ttl", politica.ttl, TTL_MINIMO, TTL_MAXIMO)
    problemas += _fora_da_faixa("limite_por_conta", politica.limite_por_conta, 1, LIMITE_POR_CONTA_ANUNCIADO)
    problemas += _violacoes_dos_controles(politica)
    if not politica.justificativa.strip():
        problemas.append("justificativa vazia: toda decisão de A3 precisa dizer por quê")
    return problemas


def _converter(proposta: PoliticaA3 | dict[str, Any]) -> tuple[PoliticaA3 | None, list[str]]:
    if isinstance(proposta, PoliticaA3):
        return proposta, []
    try:
        return PoliticaA3.model_validate(proposta), []
    except ValidationError as erro:
        campos = [".".join(str(p) for p in e["loc"]) + f": {e['msg']}" for e in erro.errors()]
        return None, campos


def aprovar_politica(
    proposta: PoliticaA3 | dict[str, Any], vigente: PoliticaA3, log: Log, origem: str = "offline"
) -> PoliticaA3:
    """Devolve a política que deve valer na próxima rodada.

    Se a proposta passa nos guardrails, ela vale e a decisão vai para o log com a
    justificativa. Se não passa, a vigente continua e a rejeição vai para o log.
    ``origem`` diz quem propôs (``llm`` ou ``offline``), para a análise comparar os dois.
    """
    politica, problemas = _converter(proposta)
    if politica is not None:
        problemas = violacoes(politica)

    if problemas:
        dados = politica.model_dump() if politica is not None else proposta
        log.registrar("politica_rejeitada", quem="A3", origem=origem, proposta=dados, violacoes=problemas)
        return vigente

    log.registrar(
        "decisao_a3",
        quem="A3",
        origem=origem,
        politica=politica.model_dump(),
        ligados=politica.controles_ligados(),
        justificativa=politica.justificativa,
    )
    return politica
