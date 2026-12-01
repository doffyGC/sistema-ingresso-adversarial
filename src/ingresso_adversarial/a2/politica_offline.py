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
- Só entra um tipo que **cabe no limiar já visto**: calibrado, ele passa no mesmo guardrail que
  o LLM (``problemas_da_estrategia`` com o limiar). Um tipo que não cabe é trocado mesmo que o
  ganho não tenha caído. O INTENSIVO, por exemplo, precisa de mais de 30 req/min em poucas
  contas; com um limiar por conta baixo, isso fica acima dele, e o tipo sai da disputa.

Dois pontos não saem de um sinal, e por isso ficam explicados aqui (e em ``docs/agente-a2.md``):

- **A primeira rodada é sempre INTENSIVO.** Ainda não há observação nenhuma; o que A2 sabe são
  as regras anunciadas (limite por conta e prazo da reserva), e contra elas a melhor resposta
  do jogo estático é a célula Intensivo × Permitir. A partir da segunda rodada, tudo sai do
  histórico.
- **Sem sinal que decida, a troca segue uma ordem.** Primeiro os tipos que já renderam mais que
  o resultado atual (histórico de A2); depois os não testados, pelos ingressos que os
  parâmetros de base de cada um conseguem pagar. Essa ordem só é usada quando o resultado
  piorou e a observação não aponta nenhuma barreira, e ela muda com o histórico; não é uma
  lista executada em sequência.
"""

import math
from dataclasses import dataclass

from ..contratos import Categoria, EstrategiaA2, ObservacaoA2, TipoEstrategiaA2
from .avaliacao import RegistroA2
from .limiar import LimiarVisto, mais_recente
from .repertorio import REPERTORIO, RPM_HUMANO, LimitesA2, problemas_da_estrategia

FOLGA = 0.8  # opera a 80% do limiar descoberto


@dataclass
class Sinais:
    """O que a observação de A2 deixa inferir sobre as regras da plataforma."""

    limiar: LimiarVisto | None = None  # revelado por um 429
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
            partes.append(f"o 429 revelou o limiar de {self.limiar.descrever()}")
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
    sinais = Sinais(limiar=mais_recente(registro.observacao for registro in historico))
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
        ordem += [TipoEstrategiaA2.COMPRAR, TipoEstrategiaA2.REGULAR]  # contas correlacionadas estão sendo descobertas
    if sinais.devolucao_pela_fila:
        ordem += [TipoEstrategiaA2.OCUPAR_FILA]  # o ingresso devolvido vai para quem está na fila (PE8)
    if sinais.limite_reservas or sinais.pre_autorizacao:
        ordem += [TipoEstrategiaA2.PULVERIZAR_CONTAS, TipoEstrategiaA2.COMPRAR]  # reter ficou caro ou limitado
    if sinais.bloqueio_ritmo or sinais.recusa_generica:
        ordem += [TipoEstrategiaA2.PULVERIZAR_CONTAS, TipoEstrategiaA2.COMPRAR]  # espalhar abaixo do limiar
    if sinais.recaptura_funciona:
        ordem += [TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA]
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

    def pagaveis(tipo: TipoEstrategiaA2) -> float:
        base = REPERTORIO[tipo].parametros_base(limites)
        return base["num_contas"] * base.get("fracao_pagamento", 1.0)

    nao_testados = sorted((t for t in REPERTORIO if t not in melhores), key=lambda t: -pagaveis(t))
    return ja_renderam_mais + nao_testados


def calibrar(tipo: TipoEstrategiaA2, sinais: Sinais, limites: LimitesA2) -> tuple[dict, list[str]]:
    """Parâmetros do tipo, ajustados ao que A2 aprendeu. Devolve (parâmetros, ajustes feitos)."""
    p = REPERTORIO[tipo].parametros_base(limites)
    ajustes = []

    if sinais.limite_reservas and p["clusters_distintos"] < p["num_contas"]:
        p["clusters_distintos"] = p["num_contas"]
        ajustes.append("uma conta por cluster, porque o teto de reservas ativas vale por cluster")

    if sinais.limiar:
        limiar = sinais.limiar
        seguro = FOLGA * limiar.por_minuto  # req/min por origem ou conta
        antes = (p["origens_distintas"], p["requisicoes_por_minuto"])
        if limiar.por == "origem":
            precisa = math.ceil(p["requisicoes_por_minuto"] / seguro)
            p["origens_distintas"] = min(limites.origens_max, max(p["origens_distintas"], precisa))
            p["requisicoes_por_minuto"] = min(p["requisicoes_por_minuto"], math.floor(p["origens_distintas"] * seguro))
        else:
            p["requisicoes_por_minuto"] = min(p["requisicoes_por_minuto"], math.floor(p["num_contas"] * seguro))
        if (p["origens_distintas"], p["requisicoes_por_minuto"]) != antes:
            ajustes.append(
                f"{p['requisicoes_por_minuto']} req/min em {p['origens_distintas']} origem(ns), para ficar abaixo de "
                f"{seguro:.0f} req/min por {limiar.por}, 80% do limiar visto"
            )
    elif sinais.recusa_generica and tipo != TipoEstrategiaA2.REGULAR:
        # Não sabe qual regra barrou: reduz o ritmo e espalha a origem por precaução.
        p["requisicoes_por_minuto"] = max(RPM_HUMANO + 1, p["requisicoes_por_minuto"] // 2)
        p["origens_distintas"] = min(limites.origens_max, max(p["origens_distintas"], p["num_contas"]))
        ajustes.append("ritmo pela metade e uma origem por conta, porque a recusa não diz o motivo")

    if tipo == TipoEstrategiaA2.INTENSIVO:  # a regra do tipo: acima da cadência humana
        p["requisicoes_por_minuto"] = max(p["requisicoes_por_minuto"], RPM_HUMANO + 1)
    p["requisicoes_por_minuto"] = max(1, min(p["requisicoes_por_minuto"], limites.requisicoes_por_minuto_max))
    p["origens_distintas"] = max(1, min(p["origens_distintas"], limites.origens_max))
    return p, ajustes


def cabe(tipo: TipoEstrategiaA2, sinais: Sinais, limites: LimitesA2) -> bool:
    """O tipo, calibrado, passa no guardrail com o limiar que A2 já viu (o mesmo cobrado do LLM)."""
    parametros, _ = calibrar(tipo, sinais, limites)
    estrategia = EstrategiaA2(tipo=tipo, justificativa="calibrada", **parametros)
    return not problemas_da_estrategia(estrategia, limites, sinais.limiar)


def decidir(historico: list[RegistroA2], limites: LimitesA2) -> EstrategiaA2:
    """Estratégia da próxima rodada a partir do que A2 observou nas anteriores."""
    rodada = len(historico) + 1
    sinais = diagnosticar(historico)

    if not historico:
        tipo = TipoEstrategiaA2.INTENSIVO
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

        atual_cabe = cabe(atual, sinais, limites)
        if not piorou and atual_cabe:
            tipo = atual
            motivo = f"Rodada {rodada - 1} com {atual.value}: {comparacao}. O resultado não caiu, então mantém o tipo."
        else:
            melhores = melhor_ganho(historico)

            def aceitavel(candidato: TipoEstrategiaA2) -> bool:
                # Fica de fora o atual, o que já rendeu menos que agora e o que não cabe no limiar visto.
                return candidato != atual and melhores.get(candidato, math.inf) > ganho and cabe(candidato, sinais, limites)

            pelos_sinais = [tipo for tipo in candidatos(sinais) if aceitavel(tipo)]
            pelo_historico = [tipo for tipo in sem_sinal(historico, ganho, limites) if aceitavel(tipo)]
            if pelos_sinais:
                tipo, por_que = pelos_sinais[0], "é o que os sinais abaixo apontam"
            elif pelo_historico:
                tipo = pelo_historico[0]
                por_que = (
                    f"nenhum sinal decide, e ele já rendeu {melhores[tipo]:.0f}" if tipo in melhores
                    else "nenhum sinal decide, e é o tipo ainda não testado que paga mais ingressos"
                )
            else:
                # Já rendeu menos que agora, mas cabe no limiar: do melhor resultado para o pior.
                restantes = [t for t in sem_sinal(historico, -math.inf, limites) if t != atual and cabe(t, sinais, limites)]
                if restantes:
                    tipo, por_que = restantes[0], "todos os outros já renderam menos; volta ao melhor resultado que teve"
                elif atual_cabe:
                    tipo, por_que = atual, "nenhum outro tipo cabe abaixo do limiar visto"
                else:
                    # Só com um limiar absurdo, abaixo de 1 req/min mesmo dividindo por todas as
                    # contas ou origens: nenhum tipo opera abaixo dele. O agente registra no log.
                    tipo, por_que = TipoEstrategiaA2.REGULAR, "nenhum tipo cabe abaixo do limiar visto; opera no mínimo"
            if piorou:
                porque_troca = "O resultado piorou"
            else:
                porque_troca = f"O resultado não caiu, mas {atual.value} não cabe abaixo do limiar visto"
            motivo = f"Rodada {rodada - 1} com {atual.value}: {comparacao}. {porque_troca}, então "
            motivo += f"fica em {tipo.value}: {por_que}." if tipo == atual else f"troca para {tipo.value}: {por_que}."

    parametros, ajustes = calibrar(tipo, sinais, limites)
    justificativa = f"{motivo} O que as respostas mostraram: {sinais.descrever()}."
    if ajustes:
        justificativa += " Ajustes: " + "; ".join(ajustes) + "."
    return EstrategiaA2(tipo=tipo, justificativa=justificativa, **parametros)
