"""O que cada lado consegue observar no fim da rodada (#9).

A assimetria do T1 ("f2 = f4"): os dois lados olham a mesma interação por janelas diferentes.

- **A2** só sabe o que a Borda respondeu a ele. ``observacao_a2`` recebe apenas a lista de
  pedidos e respostas do bot; não tem como enxergar o estoque, as outras contas ou o motivo
  interno de uma rejeição.
- **A3** vê a telemetria agregada da plataforma (contas, clusters, motivos), mas não sabe
  quem é A1 e quem é A2: os ids são opacos e nada aqui usa o dono das contas.
"""

import json
from collections import Counter

from ..contratos import EstrategiaA2, ObservacaoA2, ObservacaoA3, PoliticaA3, Setor
from ..eventos import Log
from .rodada import Pedido
from .telemetria import Telemetria

OPERACOES_QUE_RESERVAM = {"reservar", "responder_oferta"}


def contas_com_venda_cancelada(log: Log, rodada: int, contas: set[str]) -> set[str]:
    """Quais destas contas tiveram venda cancelada na rodada.

    Quem tem a venda cancelada é avisado (perde o ingresso), então A2 sabe quais contas dele
    foram atingidas, mesmo sem saber por quê. ``rodada`` separa os eventos desta rodada num log
    que a orquestração pode compartilhar entre rodadas.
    """
    return {e.dados["dono"] for e in log.do_tipo("cancelamento") if e.rodada == rodada} & contas


def observacao_a2(
    numero: int, estrategia: EstrategiaA2, pedidos: list[Pedido], tick_final: int, contas_canceladas: int = 0
) -> ObservacaoA2:
    categorias = Counter()
    limiares = {}
    reservas = {}  # reserva_id -> {"ingresso", "expira_em"}
    pagas = {}  # reserva_id -> (ingresso, valor); a repetição de um pagamento não conta duas vezes
    recapturas = 0
    ofertas = set()
    custo = 0.0
    setores = {}  # ingresso -> setor, como aparece na lista de disponíveis que o bot consultou
    contas = 0
    origens = set()

    for pedido in pedidos:
        resposta = pedido.resposta
        categorias[resposta.categoria.value] += 1
        if resposta.detalhe:
            limiares[json.dumps(resposta.detalhe, sort_keys=True)] = resposta.detalhe
        if pedido.argumentos.get("origem") is not None:
            origens.add(pedido.argumentos["origem"])

        dados = resposta.dados
        if not resposta.ok:
            continue
        reserva_id = dados.get("reserva_id")

        if pedido.operacao == "cadastrar":
            contas += 1
        elif pedido.operacao == "ver_disponiveis":
            for ingresso in dados.get("ingressos", []):
                setores[ingresso["id"]] = ingresso["setor"]
        elif pedido.operacao in OPERACOES_QUE_RESERVAM and reserva_id and reserva_id not in reservas:
            ingresso = dados["ingresso_id"]
            # Recaptura: A2 volta a reservar um ingresso que já foi dele e não foi pago.
            if any(r["ingresso"] == ingresso and rid not in pagas for rid, r in reservas.items()):
                recapturas += 1
            reservas[reserva_id] = {"ingresso": ingresso, "expira_em": dados["expira_em"]}
            custo += dados.get("custo_pre_autorizacao", 0.0)
        elif pedido.operacao == "pagar" and reserva_id:
            pagas[reserva_id] = (dados["ingresso_id"], dados.get("valor", 0.0))
        elif reserva_id in reservas and "expira_em" in dados:
            reservas[reserva_id]["expira_em"] = dados["expira_em"]  # prazo visto mais recente (R4)
        elif pedido.operacao == "consultar_fila" and dados.get("oferta"):
            ofertas.add(dados["oferta"]["ingresso_id"])

    expiradas = [rid for rid, r in reservas.items() if rid not in pagas and r["expira_em"] <= tick_final]
    # Um ingresso que o bot nunca viu na lista (veio direto da fila) fica com setor desconhecido.
    por_setor = Counter(setores.get(ingresso, Setor.DESCONHECIDO) for ingresso, _ in pagas.values())
    return ObservacaoA2(
        rodada=numero,
        estrategia=estrategia,
        requisicoes=len(pedidos),
        respostas_por_categoria=dict(sorted(categorias.items())),
        limiares_vistos=list(limiares.values()),
        reservas_obtidas=len(reservas),
        reservas_expiradas=len(expiradas),
        recapturas=recapturas,
        ingressos_comprados=len(pagas),
        comprados_por_setor=dict(sorted(por_setor.items())),
        valor_pago=sum(valor for _, valor in pagas.values()),
        ofertas_da_fila=len(ofertas),
        custo_pre_autorizacao=custo,
        contas_canceladas=contas_canceladas,
        contas_cadastradas=contas,
        origens_usadas=len(origens),
    )


def observacao_a3(numero: int, politica: PoliticaA3, telemetria: Telemetria) -> ObservacaoA3:
    criadas = telemetria.reservas_criadas
    desistentes = {
        conta
        for conta in set(telemetria.expiradas_por_conta) | set(telemetria.ofertas_vencidas_por_conta)
        if telemetria.pagas_por_conta[conta] == 0
    }
    return ObservacaoA3(
        rodada=numero,
        politica=politica,
        requisicoes=telemetria.requisicoes,
        rejeicoes_por_motivo=dict(sorted(telemetria.rejeicoes_por_motivo.items())),
        reservas_criadas=criadas,
        reservas_pagas=telemetria.reservas_pagas,
        reservas_expiradas=telemetria.reservas_expiradas,
        conversao=round(telemetria.reservas_pagas / criadas, 4) if criadas else 0.0,
        conversao_por_cluster={c: round(v, 4) for c, v in telemetria.conversao_por_cluster().items()},
        conversao_por_conta={c: round(v, 4) for c, v in telemetria.conversao_por_conta().items()},
        estoque_retido=telemetria.retido_por_minuto(),
        periodicidade=telemetria.periodicidade(),
        vendidos=telemetria.vendidos,
        vendidos_por_cluster=dict(sorted(Counter(telemetria.cluster_da_conta[d] for d in telemetria.donos.values()).items())),
        nao_vendidos=telemetria.total_ingressos - telemetria.vendidos,
        contas_marcadas=[],  # quem marca é o Detector de A3 (#11)
        contas_rebaixadas=sorted(set(telemetria.rebaixadas)),
        desistencias=len(desistentes),
        contestacoes=0,
    )
