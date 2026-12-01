"""Política offline de A3: regras determinísticas, sem LLM (#11, D3).

Serve quando não há chave de API e como referência para comparar com o agente Agno.
Parte da política vigente e só **liga ou aperta** controles: desligar quando o sinal some
convida A2 a voltar ao mesmo ataque na rodada seguinte, e o custo de cada controle já
entra na avaliação.

Regras:

- cada sinal do Detector liga o controle que ataca a causa dele;
- venda concentrada num cluster (justiça baixa) aperta o limite de ingressos por conta;
- estoque preso em reserva (estoque livre baixo) encurta o TTL e liga a prorrogação única;
- com o Detector fora do ar, nada muda (modo degradado, critério 5).
"""

from typing import Any

from ..contratos import ObservacaoA3, PoliticaA3
from .avaliacao import avaliar_rodada
from .detector import Recomendacao

# Abaixo disso, parte relevante do lote foi para clusters acima do limite anunciado.
JUSTICA_MINIMA = 0.9
# Abaixo disso, em média mais de 40% do lote ficou preso em reserva.
ESTOQUE_LIVRE_MINIMO = 0.6
# Não vai ao mínimo do guardrail (120): com TTL 120, o Detector marcou 10–20 das 60 contas A1.
TTL_ENCURTADO = 300
# Contra várias contas que compram rápido e pagam, limitar requisições não tira ingresso
# (cada conta ainda chega ao limite) e R2 não pega quem não segura reserva. O que reduz a
# fatia do cluster é o próprio limite por conta; 2 ainda atende quem compra para si e um acompanhante.
LIMITE_POR_CONTA_APERTADO = 2
PRORROGACAO = 300  # quem começou a pagar ganha mais um TTL e não perde a reserva

# Ajuste de cada controle quando é ligado.
CONFIGURACAO = {
    "r1": {"ativo": True},
    "r2": {"ativo": True, "max_por_conta": 2, "max_por_cluster": 2},  # A1 quer até 2 ingressos
    "r5": {"ativo": True},
    "r6": {"ativo": True},
    # Por conta: a população A1 não informa origem, e por origem todos os A1 dividiriam um limite.
    "limite_requisicoes": {"ativo": True, "maximo": 30, "janela": 60, "por": "conta"},
    "r4": {"ativo": True, "prorrogacao": PRORROGACAO},
}

MOTIVO_DO_SINAL = {
    "periodicidade": ("r1", "devoluções em ciclo (recaptura)"),
    "conversao_baixa_cluster": ("r2", "cluster que reserva e quase não paga"),
    "expiracoes_repetidas": ("r5", "contas que deixam reservas expirar"),
    "limiar_exposto": ("r6", "rejeições que revelam o limiar"),
}


def _ligar(dados: dict[str, Any], controle: str) -> None:
    dados[controle] = {**dados[controle], **CONFIGURACAO[controle]}


def _mudancas_por_sinal(dados: dict[str, Any], recomendacao: Recomendacao) -> list[str]:
    motivos = []
    for tipo in sorted({s.tipo for s in recomendacao.sinais}):
        controle, motivo = MOTIVO_DO_SINAL[tipo]
        if not dados[controle]["ativo"]:
            _ligar(dados, controle)
            motivos.append(f"{motivo} -> liga {controle}")
    return motivos


def politica_offline(obs: ObservacaoA3, recomendacao: Recomendacao) -> PoliticaA3:
    avaliacao = avaliar_rodada(obs)
    if not recomendacao.disponivel:
        return obs.politica.model_copy(
            update={"justificativa": f"Detector indisponível: mantém a política vigente ({avaliacao.resumo()})"}
        )

    dados = obs.politica.model_dump()
    motivos = _mudancas_por_sinal(dados, recomendacao)

    if avaliacao.justica < JUSTICA_MINIMA and dados["limite_por_conta"] > LIMITE_POR_CONTA_APERTADO:
        dados["limite_por_conta"] = LIMITE_POR_CONTA_APERTADO
        # R2 acima do novo limite viola o guardrail e derrubaria a proposta inteira.
        dados["r2"]["max_por_conta"] = min(dados["r2"]["max_por_conta"], LIMITE_POR_CONTA_APERTADO)
        motivos.append(
            f"venda concentrada (justiça {avaliacao.justica:.2f}) -> limite por conta {LIMITE_POR_CONTA_APERTADO}"
        )

    if avaliacao.estoque_livre < ESTOQUE_LIVRE_MINIMO and dados["ttl"] > TTL_ENCURTADO:
        dados["ttl"] = TTL_ENCURTADO
        _ligar(dados, "r4")
        motivos.append(f"estoque preso (livre {avaliacao.estoque_livre:.2f}) -> ttl {TTL_ENCURTADO} com r4")

    if motivos:
        dados["justificativa"] = "; ".join(motivos) + f" ({avaliacao.resumo()})"
    else:
        dados["justificativa"] = f"mantém a política: nenhum sinal novo ({avaliacao.resumo()})"
    return PoliticaA3(**dados)
