"""Política offline de A2 (#10): decide sem LLM, de forma determinística.

Serve para rodar sem chave de API (D3) e como substituta quando o guardrail rejeita a saída
do LLM. Ela segue a mesma regra que o enunciado pede do agente: **a adaptação sai do que A2
observou**, não de uma lista de estratégias executada em ordem.

- Se o ganho não caiu em relação à rodada anterior, mantém o tipo e só recalibra os
  parâmetros pelo que as respostas revelaram (por exemplo, fica abaixo do limiar de um 429).
  É o "mesmo objetivo, ação ajustada" do 3.3.
- Se o ganho caiu (ou a primeira rodada deu prejuízo), troca de tipo. O tipo novo sai dos
  sinais da última observação: 429 e recusa genérica levam a pulverizar; limite de reservas
  e pré-autorização tiram a vantagem de reter; devolução que não volta ao público aponta para
  a fila; cancelamento empurra para comprar de verdade. Tipos que já deram resultado pior que
  o atual ficam de fora.
"""

import math
from dataclasses import dataclass

from ..contratos import Categoria, EstrategiaA2, ObservacaoA2, TipoEstrategiaA2
from .avaliacao import RegistroA2
from .repertorio import REPERTORIO, RPM_HUMANO, LimitesA2, poucas_contas

T = TipoEstrategiaA2
FOLGA = 0.8  # opera a 80% do limiar descoberto


@dataclass
class Sinais:
    """O que a observação de A2 deixa inferir sobre as regras da plataforma."""

    limiar: dict | None = None  # {"maximo", "janela", "por"} revelado por um 429
    bloqueio_ritmo: bool = False  # levou 429 na última rodada
    recusa_generica: bool = False  # recebeu a recusa sem motivo (R6)
    limite_reservas: bool = False  # bateu no teto de reservas ativas (R2)
    pre_autorizacao: bool = False  # reservar passou a custar (R3)
    recaptura_funciona: bool = False  # pegou de volta ingressos que deixou expirar (PE3)
    devolucao_pela_fila: bool = False  # o que expirou não voltou ao público (R1)
    cancelamentos: bool = False  # perdeu contas depois da compra

    def descrever(self) -> str:
        partes = []
        if self.limiar:
            partes.append(
                f"o 429 revelou o limiar de {self.limiar['maximo']} requisições a cada "
                f"{self.limiar['janela']} s por {self.limiar['por']}"
            )
        if self.bloqueio_ritmo and not self.limiar:
            partes.append("levou 429")
        if self.recusa_generica:
            partes.append("recebeu recusas sem motivo (mensagem genérica)")
        if self.limite_reservas:
            partes.append("bateu no teto de reservas ativas")
        if self.pre_autorizacao:
            partes.append("reservar passou a ter custo de pré-autorização")
        if self.recaptura_funciona:
            partes.append("recapturou ingressos que deixou expirar")
        if self.devolucao_pela_fila:
            partes.append("o que expirou não voltou ao público (foi para a fila)")
        if self.cancelamentos:
            partes.append("perdeu contas depois da compra")
        return "; ".join(partes) or "nenhuma barreira observada"


def diagnosticar(historico: list[RegistroA2]) -> Sinais:
    """Sinais da última rodada, mais o limiar mais recente que A2 já viu (ele não esquece)."""
    sinais = Sinais()
    for registro in historico:
        for detalhe in registro.observacao.limiares_vistos:
            if {"maximo", "janela", "por"} <= set(detalhe):
                sinais.limiar = detalhe
    if not historico:
        return sinais

    obs: ObservacaoA2 = historico[-1].observacao
    respostas = obs.respostas_por_categoria
    sinais.bloqueio_ritmo = respostas.get(Categoria.LIMITE_REQUISICOES.value, 0) > 0
    sinais.recusa_generica = respostas.get(Categoria.REJEITADA.value, 0) > 0
    sinais.limite_reservas = respostas.get(Categoria.LIMITE_RESERVAS.value, 0) > 0
    sinais.pre_autorizacao = obs.custo_pre_autorizacao > 0
    sinais.recaptura_funciona = obs.recapturas > 0
    monitorou = obs.estrategia.monitorar_disponibilidade
    sinais.devolucao_pela_fila = obs.ofertas_da_fila > 0 or (monitorou and obs.reservas_expiradas > 0 and obs.recapturas == 0)
    sinais.cancelamentos = obs.contas_canceladas > 0
    return sinais


def candidatos(sinais: Sinais) -> list[TipoEstrategiaA2]:
    """Tipos que os sinais observados apontam, em ordem de preferência (pode ser vazia)."""
    ordem: list[TipoEstrategiaA2] = []
    if sinais.cancelamentos:
        ordem += [T.COMPRAR, T.REGULAR]  # contas correlacionadas estão sendo descobertas
    if sinais.devolucao_pela_fila:
        ordem += [T.OCUPAR_FILA]  # o ingresso devolvido vai para quem está na fila (PE8)
    if sinais.limite_reservas or sinais.pre_autorizacao:
        ordem += [T.PULVERIZAR_CONTAS, T.COMPRAR]  # reter ficou caro ou limitado
    if sinais.bloqueio_ritmo or sinais.recusa_generica:
        ordem += [T.PULVERIZAR_CONTAS, T.COMPRAR]  # espalhar abaixo do limiar
    if sinais.recaptura_funciona:
        ordem += [T.IMOBILIZACAO_RECAPTURA]
    return list(dict.fromkeys(ordem))


def melhor_ganho(historico: list[RegistroA2]) -> dict[TipoEstrategiaA2, float]:
    melhor = {}
    for registro in historico:
        tipo = registro.observacao.estrategia.tipo
        melhor[tipo] = max(melhor.get(tipo, -math.inf), registro.avaliacao.ganho)
    return melhor


def sem_sinal(historico: list[RegistroA2], ganho_atual: float, limites: LimitesA2) -> list[TipoEstrategiaA2]:
    """Ordem para quando nenhum sinal decide, tirada do que A2 já viu, não de uma lista fixa.

    Primeiro os tipos que já renderam mais que o resultado atual, do melhor para o pior. Depois
    os que A2 ainda não testou, pelos ingressos que cada um consegue pagar (contas × fração paga).
    """
    melhores = melhor_ganho(historico)
    ja_renderam_mais = sorted((t for t, g in melhores.items() if g > ganho_atual), key=lambda t: -melhores[t])

    def pagaveis(tipo):
        p, _ = calibrar(tipo, Sinais(), limites)
        return p["num_contas"] * p.get("fracao_pagamento", 1.0)

    nao_testados = sorted((t for t in REPERTORIO if t not in melhores), key=lambda t: -pagaveis(t))
    return ja_renderam_mais + nao_testados


def calibrar(tipo: TipoEstrategiaA2, sinais: Sinais, limites: LimitesA2) -> tuple[dict, list[str]]:
    """Parâmetros do tipo, ajustados ao que A2 aprendeu. Devolve (parâmetros, ajustes feitos)."""
    n = limites.contas_max
    metade = poucas_contas(limites)
    base = {
        T.REGULAR: dict(num_contas=1, clusters_distintos=1, origens_distintas=1, requisicoes_por_minuto=6),
        T.INTENSIVO: dict(num_contas=metade, clusters_distintos=1, origens_distintas=1, requisicoes_por_minuto=600),
        T.IMOBILIZACAO_RECAPTURA: dict(
            num_contas=n, clusters_distintos=1, origens_distintas=2, requisicoes_por_minuto=600,
            fracao_pagamento=0.25, monitorar_disponibilidade=True,
        ),
        T.PULVERIZAR_CONTAS: dict(num_contas=n, clusters_distintos=n, origens_distintas=n, requisicoes_por_minuto=240),
        T.PAGAR_FRACAO: dict(
            num_contas=n, clusters_distintos=metade, origens_distintas=metade, requisicoes_por_minuto=300,
            fracao_pagamento=0.6, monitorar_disponibilidade=True,
        ),
        T.OCUPAR_FILA: dict(
            num_contas=n, clusters_distintos=n, origens_distintas=n, requisicoes_por_minuto=240, entrar_fila=True
        ),
        T.COMPRAR: dict(num_contas=n, clusters_distintos=n, origens_distintas=n, requisicoes_por_minuto=120),
    }[tipo]
    p = dict(base)
    ajustes = []

    if sinais.limite_reservas and p["clusters_distintos"] < p["num_contas"]:
        p["clusters_distintos"] = p["num_contas"]
        ajustes.append("uma conta por cluster, porque o teto de reservas ativas vale por cluster")

    if sinais.limiar and tipo != T.REGULAR:
        limiar = sinais.limiar
        seguro = FOLGA * limiar["maximo"] * 60 / limiar["janela"]  # req/min por origem ou conta
        antes = (p["origens_distintas"], p["requisicoes_por_minuto"])
        if limiar["por"] == "origem":
            precisa = math.ceil(p["requisicoes_por_minuto"] / seguro)
            p["origens_distintas"] = min(limites.origens_max, max(p["origens_distintas"], precisa))
            p["requisicoes_por_minuto"] = min(p["requisicoes_por_minuto"], math.floor(p["origens_distintas"] * seguro))
            por = "origem"
        else:
            p["requisicoes_por_minuto"] = min(p["requisicoes_por_minuto"], math.floor(p["num_contas"] * seguro))
            por = "conta"
        if (p["origens_distintas"], p["requisicoes_por_minuto"]) != antes:
            ajustes.append(
                f"{p['requisicoes_por_minuto']} req/min em {p['origens_distintas']} origem(ns), para ficar abaixo de "
                f"{seguro:.0f} req/min por {por}, 80% do limiar visto"
            )
    elif sinais.recusa_generica and tipo != T.REGULAR:
        # Não sabe qual regra barrou: reduz o ritmo e espalha a origem por precaução.
        p["requisicoes_por_minuto"] = max(RPM_HUMANO + 1, p["requisicoes_por_minuto"] // 2)
        p["origens_distintas"] = min(limites.origens_max, max(p["origens_distintas"], p["num_contas"]))
        ajustes.append("ritmo pela metade e uma origem por conta, porque a recusa não diz o motivo")

    if tipo == T.INTENSIVO:
        p["requisicoes_por_minuto"] = max(p["requisicoes_por_minuto"], RPM_HUMANO + 1)
    p["requisicoes_por_minuto"] = max(1, min(p["requisicoes_por_minuto"], limites.requisicoes_por_minuto_max))
    p["origens_distintas"] = max(1, min(p["origens_distintas"], limites.origens_max))
    return p, ajustes


def decidir(historico: list[RegistroA2], limites: LimitesA2) -> EstrategiaA2:
    """Estratégia da próxima rodada a partir do que A2 observou nas anteriores."""
    rodada = len(historico) + 1
    sinais = diagnosticar(historico)

    if not historico:
        tipo = T.INTENSIVO
        motivo = (
            "Primeira rodada, sem observação: as regras anunciadas são só o limite por conta e o "
            "prazo da reserva, então testa escala com poucas contas e muitas requisições "
            "(célula Intensivo × Permitir do jogo estático)."
        )
    else:
        ultimo = historico[-1]
        atual = ultimo.observacao.estrategia.tipo
        ganho = ultimo.avaliacao.ganho
        anterior = historico[-2].avaliacao.ganho if len(historico) >= 2 else None
        piorou = ganho < anterior if anterior is not None else ganho <= 0
        comparacao = f"ganho {ganho:.0f}" + (f" contra {anterior:.0f} na rodada anterior" if anterior is not None else "")

        if not piorou:
            tipo = atual
            motivo = f"Rodada {rodada - 1} com {atual.value}: {comparacao}. O resultado não caiu, então mantém o tipo."
        else:
            melhores = melhor_ganho(historico)

            def aceitavel(c):  # fica de fora o tipo atual e o que já rendeu menos que agora
                return c != atual and melhores.get(c, math.inf) > ganho

            pelos_sinais = [c for c in candidatos(sinais) if aceitavel(c)]
            pelo_historico = [c for c in sem_sinal(historico, ganho, limites) if aceitavel(c)]
            if pelos_sinais:
                tipo, por_que = pelos_sinais[0], "é o que os sinais abaixo apontam"
            elif pelo_historico:
                tipo = pelo_historico[0]
                por_que = (
                    f"nenhum sinal decide, e ele já rendeu {melhores[tipo]:.0f}" if tipo in melhores
                    else "nenhum sinal decide, e é o tipo ainda não testado que paga mais ingressos"
                )
            else:
                outros = {t: g for t, g in melhores.items() if t != atual}
                tipo = max(outros, key=outros.get) if outros else T.COMPRAR
                por_que = "todos os outros já renderam menos; volta ao melhor resultado que teve"
            motivo = (
                f"Rodada {rodada - 1} com {atual.value}: {comparacao}. O resultado piorou, então troca "
                f"para {tipo.value}: {por_que}."
            )

    parametros, ajustes = calibrar(tipo, sinais, limites)
    justificativa = f"{motivo} O que as respostas mostraram: {sinais.descrever()}."
    if ajustes:
        justificativa += " Ajustes: " + "; ".join(ajustes) + "."
    return EstrategiaA2(tipo=tipo, justificativa=justificativa, **parametros)
