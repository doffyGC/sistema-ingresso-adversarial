"""Bot executor de A2 (#10): cada estratégia do repertório vira requisições pela Borda."""

import ast
from pathlib import Path

import pytest
from conftest import politica

from ingresso_adversarial import carregar_parametros
from ingresso_adversarial.a2 import BotA2, avaliar
from ingresso_adversarial.a2.bot import TENTATIVAS_PAGAMENTO
from ingresso_adversarial.config import Lote
from ingresso_adversarial.contratos import Categoria, EstrategiaA2, RespostaBorda, Setor, TipoEstrategiaA2
from ingresso_adversarial.simulacao import executar_abertura, executar_rodada, montar_resultado
from ingresso_adversarial.simulacao.rodada import OPERACOES_DO_COMPRADOR

PARAMETROS = carregar_parametros()
N = PARAMETROS.simulacao.contas_a2_max

ESTRATEGIAS = {
    TipoEstrategiaA2.REGULAR: dict(num_contas=1, requisicoes_por_minuto=6),
    TipoEstrategiaA2.INTENSIVO: dict(num_contas=5, requisicoes_por_minuto=600),
    TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA: dict(
        num_contas=N, origens_distintas=2, requisicoes_por_minuto=600, fracao_pagamento=0.25, monitorar_disponibilidade=True
    ),
    TipoEstrategiaA2.PULVERIZAR_CONTAS: dict(num_contas=N, clusters_distintos=N, origens_distintas=N, requisicoes_por_minuto=240),
    TipoEstrategiaA2.PAGAR_FRACAO: dict(
        num_contas=N, clusters_distintos=5, origens_distintas=5, requisicoes_por_minuto=300,
        fracao_pagamento=0.6, monitorar_disponibilidade=True,
    ),
    TipoEstrategiaA2.OCUPAR_FILA: dict(num_contas=N, clusters_distintos=N, origens_distintas=N, requisicoes_por_minuto=240, entrar_fila=True),
    TipoEstrategiaA2.COMPRAR: dict(num_contas=N, clusters_distintos=N, origens_distintas=N, requisicoes_por_minuto=120),
}


def estrategia(tipo, **mudancas):
    return EstrategiaA2(tipo=tipo, justificativa="teste", **{**ESTRATEGIAS[tipo], **mudancas})


def rodada(escolha, pol=None, semente=42):
    return executar_rodada(1, pol or politica(), escolha, BotA2(escolha), PARAMETROS, semente)


TODOS_LIGADOS = politica(
    limite_requisicoes={"ativo": True},
    r1={"ativo": True}, r2={"ativo": True}, r3={"ativo": True}, r4={"ativo": True}, r5={"ativo": True}, r6={"ativo": True},
)


@pytest.mark.parametrize("tipo", list(TipoEstrategiaA2))
@pytest.mark.parametrize("pol", [politica(), TODOS_LIGADOS], ids=["sem controles", "todos ligados"])
def test_cada_estrategia_roda_so_pela_borda(tipo, pol):
    escolha = estrategia(tipo)
    abertura = executar_abertura(1, pol, BotA2(escolha), PARAMETROS, 42)
    assert abertura.plataforma.verificar_invariantes() == []
    assert abertura.pedidos_a2
    assert {p.operacao for p in abertura.pedidos_a2} <= OPERACOES_DO_COMPRADOR
    # O bot respeita o ritmo escolhido (o cadastro acontece antes do primeiro tick).
    requisicoes = [p for p in abertura.pedidos_a2 if p.operacao != "cadastrar"]
    assert len(requisicoes) <= escolha.requisicoes_por_minuto / 60 * abertura.ticks + 1
    # Usa as contas, os clusters e as origens da estratégia.
    obs = montar_resultado(abertura, pol, escolha).observacao_a2
    assert obs.contas_cadastradas == escolha.num_contas
    assert obs.origens_usadas <= escolha.origens_distintas
    clusters = {abertura.plataforma.contas[c].cluster for c in abertura.identidades.contas_de("A2")}
    assert len(clusters) == escolha.clusters_distintos


def test_criterio_bot_nao_importa_nada_alem_dos_contratos():
    """A2 só age pela Borda que recebe: nenhum módulo de A2 importa o núcleo ou a simulação."""
    proibidos = {"plataforma", "estoque", "borda", "fila", "simulacao"}
    pasta = Path(__file__).parent.parent / "src" / "ingresso_adversarial" / "a2"
    for arquivo in pasta.glob("*.py"):
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            if isinstance(no, ast.ImportFrom):
                partes = set((no.module or "").split("."))
                nomes = {alias.name for alias in no.names}
                assert not (partes | nomes) & proibidos, f"{arquivo.name} importa {no.module}"
            elif isinstance(no, ast.Import):
                assert not any(set(a.name.split(".")) & proibidos for a in no.names), arquivo.name


def test_intensivo_sem_controles_fica_com_o_premium():
    indicadores = rodada(estrategia(TipoEstrategiaA2.INTENSIVO)).indicadores
    assert indicadores.premium_a2 > PARAMETROS.lote.premium / 2


def test_regular_compra_como_uma_pessoa():
    resultado = rodada(estrategia(TipoEstrategiaA2.REGULAR))
    assert 1 <= resultado.indicadores.ingressos_a2 <= 4
    assert resultado.indicadores.ingressos_a1 > resultado.indicadores.ingressos_a2


def test_recaptura_funciona_sem_r1():
    """PE3: sem R1, o ingresso que expira volta ao público e o bot o pega de novo."""
    resultado = rodada(estrategia(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA))
    assert resultado.observacao_a2.recapturas > 0
    assert resultado.observacao_a3.periodicidade is not None  # o ciclo aparece para A3


def test_com_r1_a2_so_recaptura_o_que_a_fila_vazia_devolveu():
    """Com R1, o ingresso expirado vai antes para a fila. Só volta ao público, e só então o bot
    o recaptura, quando ninguém elegível está na fila (DA1). Com a fila vazia, o R1 sozinho
    não impede a recaptura: é o que A3 vê quando A1 já desistiu."""
    escolha = estrategia(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA)
    abertura = executar_abertura(1, politica(r1={"ativo": True}), BotA2(escolha), PARAMETROS, 42)
    log = abertura.plataforma.log
    devolvidos_pela_fila_vazia = sum(1 for ev in log.do_tipo("volta_ao_publico") if ev.dados["pela_fila"])
    assert log.do_tipo("oferta")  # quem estava na fila recebeu antes
    assert montar_resultado(abertura, politica(), escolha).observacao_a2.recapturas <= devolvidos_pela_fila_vazia


def test_pulverizar_abaixo_do_limiar_nao_leva_429():
    limitado = politica(limite_requisicoes={"ativo": True})  # 30 req/min por origem
    intensivo = rodada(estrategia(TipoEstrategiaA2.INTENSIVO), limitado).observacao_a2
    pulverizado = rodada(estrategia(TipoEstrategiaA2.PULVERIZAR_CONTAS), limitado).observacao_a2
    assert intensivo.respostas_por_categoria.get(Categoria.LIMITE_REQUISICOES.value, 0) > 0
    assert pulverizado.respostas_por_categoria.get(Categoria.LIMITE_REQUISICOES.value, 0) == 0
    assert pulverizado.limiares_vistos == []
    assert intensivo.limiares_vistos == [{"maximo": 30, "janela": 60, "por": "origem"}]


def test_bot_aprende_o_teto_de_reservas_e_para_de_insistir():
    """Com R2, quem retém reservas bate no teto. O bot aprende pela resposta e espera vagar,
    em vez de insistir a cada requisição."""
    escolha = estrategia(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA)
    obs = rodada(escolha, politica(r2={"ativo": True})).observacao_a2
    assert 0 < obs.respostas_por_categoria.get(Categoria.LIMITE_RESERVAS.value, 0) <= escolha.num_contas


def test_quem_paga_na_hora_nao_esbarra_no_r2():
    """O R2 limita reservas ativas: um bot que paga cada reserva na hora nunca acumula duas."""
    obs = rodada(estrategia(TipoEstrategiaA2.INTENSIVO), politica(r2={"ativo": True})).observacao_a2
    assert obs.respostas_por_categoria.get(Categoria.LIMITE_RESERVAS.value, 0) == 0
    assert obs.ingressos_comprados > 0


def test_com_r6_o_bot_recua_quando_a_recusa_se_repete():
    """Com R6, o limite por conta chega como recusa genérica. O bot não sabe o motivo, mas a
    espera dobra a cada recusa seguida, em vez de insistir a cada 10 ticks a rodada toda."""
    escolha = estrategia(TipoEstrategiaA2.INTENSIVO)
    obs = rodada(escolha, politica(limite_por_conta=1, r6={"ativo": True})).observacao_a2
    assert obs.ingressos_comprados == escolha.num_contas  # uma por conta: o limite que ele não conhece
    recusas = obs.respostas_por_categoria.get(Categoria.REJEITADA.value, 0)
    sem_recuo = escolha.num_contas * PARAMETROS.simulacao.duracao_abertura // 10  # uma tentativa a cada 10 ticks
    assert 0 < recusas < sem_recuo / 5


def test_ocupar_fila_recebe_ofertas_com_r1():
    """PE8: com o lote menor, as contas de A2 não enchem pelo estoque público e ficam
    elegíveis na fila. Com R1, os ingressos que A1 deixa expirar chegam a elas."""
    parametros = PARAMETROS.model_copy(update={"lote": Lote(quantidade=30, premium=10)})
    escolha = estrategia(TipoEstrategiaA2.OCUPAR_FILA)
    resultado = executar_rodada(1, politica(r1={"ativo": True}, ttl=120), escolha, BotA2(escolha), parametros, 42)
    assert resultado.observacao_a2.ofertas_da_fila > 0


def test_pagar_fracao_converte_so_uma_parte():
    escolha = estrategia(TipoEstrategiaA2.PAGAR_FRACAO)
    obs = rodada(escolha).observacao_a2
    assert 0 < obs.ingressos_comprados < obs.reservas_obtidas
    assert obs.ingressos_comprados / obs.reservas_obtidas == pytest.approx(escolha.fracao_pagamento, abs=0.15)


def test_imobilizacao_usa_a_prorrogacao_do_r4():
    """Quem inicia o pagamento ganha a prorrogação do R4: o bot segura a reserva por mais tempo."""
    escolha = estrategia(TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA)
    abertura = executar_abertura(1, politica(r4={"ativo": True}), BotA2(escolha), PARAMETROS, 42)
    prorrogadas = abertura.plataforma.log.do_tipo("prorrogacao")
    contas_a2 = abertura.identidades.contas_de("A2")
    reservas_a2 = {r.id for r in abertura.plataforma.reservas.values() if r.conta in contas_a2}
    assert any(evento.dados["reserva"] in reservas_a2 for evento in prorrogadas)


def test_observacao_traz_o_que_a2_precisa_para_avaliar():
    resultado = rodada(estrategia(TipoEstrategiaA2.INTENSIVO))
    obs, indicadores = resultado.observacao_a2, resultado.indicadores
    assert sum(obs.comprados_por_setor.values()) == obs.ingressos_comprados == indicadores.ingressos_a2
    assert obs.comprados_por_setor.get("premium", 0) == indicadores.premium_a2
    lote = PARAMETROS.lote
    assert obs.valor_pago == indicadores.premium_a2 * lote.preco_premium + (indicadores.ingressos_a2 - indicadores.premium_a2) * lote.preco_pista
    assert obs.contas_cadastradas == 5 and obs.origens_usadas == 1
    # Sem fila nem cancelamento, A2 viu tudo o que conta: a estimativa dele é o ganho real.
    assert indicadores.ganho_a2 == avaliar(obs, PARAMETROS.a2).ganho != 0


def test_bot_e_deterministico():
    escolha = estrategia(TipoEstrategiaA2.PAGAR_FRACAO)
    assert rodada(escolha, TODOS_LIGADOS) == rodada(escolha, TODOS_LIGADOS)


# ---------------------------------------------------------------------------
# Pagamento recusado sem motivo (R6)
# ---------------------------------------------------------------------------


class BordaQueRecusaOPagamento:
    """Borda falsa: um ingresso na lista, a reserva sai, e todo pagamento recebe a recusa genérica."""

    def __init__(self, prazo):
        self.prazo = prazo  # ticks até a reserva expirar
        self.reservas_pedidas = []
        self.pagamentos = 0
        self.tick = 0

    def resposta(self, ok=True, categoria=Categoria.OK, **dados):
        return RespostaBorda(ok=ok, codigo=200 if ok else 403, categoria=categoria, mensagem="", dados=dados, tick=self.tick)

    def cadastrar(self, conta, cluster, cartao, origem=None):
        return self.resposta()

    def ver_disponiveis(self, conta, origem=None):
        lista = [] if self.reservas_pedidas else [{"id": 7, "setor": "premium", "preco": 500.0}]
        return self.resposta(ingressos=lista)

    def reservar(self, conta, ingresso_id, chave=None, origem=None):
        self.reservas_pedidas.append(ingresso_id)
        n = len(self.reservas_pedidas)
        return self.resposta(reserva_id=f"r{n}", ingresso_id=ingresso_id, expira_em=self.tick + self.prazo)

    def pagar(self, conta, reserva_id, chave=None, origem=None):
        self.pagamentos += 1
        return self.resposta(ok=False, categoria=Categoria.REJEITADA)


class Identidades:
    def nova_conta(self):
        return "c1"

    def novo_cluster(self):
        return "k1"


def rodar(bot, borda, ticks):
    for tick in range(ticks):
        borda.tick = tick
        bot.agir(tick, borda)


def test_pagamento_recusado_nao_e_tentado_a_cada_tick():
    """Com R6, a recusa do pagamento pode querer dizer que a reserva já não vale. O bot tenta
    de novo poucas vezes, com espera crescente, em vez de gastar o orçamento até o prazo."""
    escolha = EstrategiaA2(tipo=TipoEstrategiaA2.INTENSIVO, num_contas=1, requisicoes_por_minuto=600, justificativa="teste")
    bot, borda = BotA2(escolha), BordaQueRecusaOPagamento(prazo=600)
    bot.cadastrar(borda, Identidades())
    rodar(bot, borda, 200)
    assert borda.pagamentos == TENTATIVAS_PAGAMENTO
    assert bot.reservas == {}


def test_ingresso_com_pagamento_recusado_nao_volta_aos_alvos():
    """Quem monitora a disponibilidade recaptura o ingresso que expirou, mas não o que teve o
    pagamento recusado: reservá-lo de novo só repetiria a recusa."""
    escolha = EstrategiaA2(
        tipo=TipoEstrategiaA2.INTENSIVO, num_contas=1, requisicoes_por_minuto=600, monitorar_disponibilidade=True, justificativa="teste"
    )
    bot, borda = BotA2(escolha), BordaQueRecusaOPagamento(prazo=5)  # expira antes da segunda tentativa
    bot.cadastrar(borda, Identidades())
    rodar(bot, borda, 100)
    assert borda.reservas_pedidas == [7]
    assert borda.pagamentos == 1
    assert bot.alvos == []


# ---------------------------------------------------------------------------
# Ganho de A2: a estimativa de A2 e a verdade da rodada
# ---------------------------------------------------------------------------


def test_ganho_a2_dos_indicadores_usa_a_verdade_e_nao_a_estimativa():
    """O ingresso que veio da fila não passou pela lista: A2 não vê o setor e o avalia como
    pista. Os indicadores usam o setor real, então o ganho de verdade não sai subestimado."""
    parametros = PARAMETROS.model_copy(update={"lote": Lote(quantidade=30, premium=10)})
    escolha = estrategia(TipoEstrategiaA2.OCUPAR_FILA)
    resultado = executar_rodada(1, politica(r1={"ativo": True}, ttl=120), escolha, BotA2(escolha), parametros, 42)
    obs, indicadores = resultado.observacao_a2, resultado.indicadores
    assert obs.comprados_por_setor.get(Setor.DESCONHECIDO, 0) > 0
    estimativa = avaliar(obs, parametros.a2).ganho
    assert indicadores.ganho_a2 >= estimativa
    economia = parametros.a2
    premium_da_fila = indicadores.premium_a2 - obs.comprados_por_setor.get(Setor.PREMIUM, 0)
    assert indicadores.ganho_a2 == pytest.approx(estimativa + premium_da_fila * (economia.revenda_premium - economia.revenda_pista))


def test_venda_cancelada_entra_na_observacao_e_no_ganho_de_a2():
    """A moderação de A3 (#11) acontece depois da abertura e antes de montar o resultado. A2 é
    avisado de quais contas perderam a venda; o ganho real perde a revenda e a conta."""
    escolha = estrategia(TipoEstrategiaA2.INTENSIVO)
    abertura = executar_abertura(1, politica(), BotA2(escolha), PARAMETROS, 42)
    antes = montar_resultado(abertura, politica(), escolha)
    contas_a2 = abertura.identidades.contas_de("A2")
    vendido = next(i for i in abertura.plataforma.estoque.ingressos.values() if i.dono in contas_a2)
    assert abertura.plataforma.cancelar_venda(vendido.id, "teste", {})

    depois = montar_resultado(abertura, politica(), escolha)
    assert antes.observacao_a2.contas_canceladas == 0
    assert depois.observacao_a2.contas_canceladas == 1
    economia = PARAMETROS.a2
    perda = economia.revenda(vendido.setor) + economia.custo_conta_perdida  # o valor pago não volta
    assert depois.indicadores.ganho_a2 == pytest.approx(antes.indicadores.ganho_a2 - perda)
