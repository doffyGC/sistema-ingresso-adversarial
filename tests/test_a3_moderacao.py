"""Moderação de A3: cancelamento a posteriori com evidência e contestação (#11, INV7)."""

from conftest import ambiente, cadastrar, politica

from ingresso_adversarial.a3.detector import Recomendacao, Sinal
from ingresso_adversarial.a3.moderacao import Moderacao, StatusCancelamento
from ingresso_adversarial.contratos import EstadoIngresso
from ingresso_adversarial.plataforma import INGRESSO_INDISPONIVEL, LIMITE_POR_CONTA


def comprar(plataforma, borda, conta, ingresso):
    reserva = borda.reservar(conta, ingresso, chave=f"r-{conta}-{ingresso}")
    assert reserva.ok
    assert borda.pagar(conta, reserva.dados["reserva_id"], chave=f"p-{conta}-{ingresso}").ok


def cenario(pol=None):
    """bot1 e bot2 (cluster kbot) compram os ingressos 1 e 2; ana (cluster kana) compra o 3."""
    plataforma, borda = ambiente(pol)
    cadastrar(borda, "bot1", "bot2", cluster="kbot")
    cadastrar(borda, "ana", cluster="kana")
    comprar(plataforma, borda, "bot1", 1)
    comprar(plataforma, borda, "bot2", 2)
    comprar(plataforma, borda, "ana", 3)
    return plataforma, borda


def confirmado(*clusters, disponivel=True):
    sinais = [Sinal(tipo="conversao_baixa_cluster", alvo=c, valor=0.0, limiar=0.2) for c in clusters]
    return Recomendacao(disponivel=disponivel, clusters_marcados=list(clusters), clusters_confirmados=list(clusters), sinais=sinais)


# ---- núcleo: restaurar uma venda cancelada ----


def test_restaurar_venda_devolve_o_ingresso_que_voltou_ao_publico():
    plataforma, _ = cenario()
    plataforma.cancelar_venda(3, "teste", {})
    assert plataforma.estoque.estado(3) == EstadoIngresso.DISPONIVEL

    assert plataforma.restaurar_venda(3, "ana", "contestação").ok

    assert plataforma.estoque.ingressos[3].dono == "ana"
    assert plataforma.verificar_invariantes() == []


def test_restaurar_venda_retira_a_oferta_da_fila():
    plataforma, borda = cenario(politica(r1={"ativo": True}))
    cadastrar(borda, "bia")
    borda.entrar_fila("bia")
    plataforma.cancelar_venda(3, "teste", {})
    assert plataforma.estoque.estado(3) == EstadoIngresso.OFERTADO_FILA

    assert plataforma.restaurar_venda(3, "ana", "contestação").ok

    assert plataforma.estoque.ingressos[3].dono == "ana"
    assert 3 not in plataforma.ofertas
    assert plataforma.verificar_invariantes() == []


def test_restaurar_venda_falha_se_outro_ja_reservou():
    plataforma, borda = cenario()
    plataforma.cancelar_venda(3, "teste", {})
    cadastrar(borda, "bia")
    assert borda.reservar("bia", 3, chave="r-bia").ok

    assert not plataforma.restaurar_venda(3, "ana", "contestação").ok

    assert plataforma.estoque.estado(3) == EstadoIngresso.RESERVADO
    assert plataforma.verificar_invariantes() == []


def test_restaurar_venda_falha_sem_excecao_se_outro_reservou_e_deixou_expirar():
    plataforma, borda = cenario()
    plataforma.cancelar_venda(3, "teste", {})
    cadastrar(borda, "bia")
    assert borda.reservar("bia", 3, chave="r-bia").ok
    plataforma.avancar(plataforma.politica.ttl + 1)
    assert plataforma.estoque.estado(3) == EstadoIngresso.DISPONIVEL

    resultado = plataforma.restaurar_venda(3, "ana", "contestação")

    assert not resultado.ok
    assert resultado.motivo == INGRESSO_INDISPONIVEL
    assert plataforma.estoque.estado(3) == EstadoIngresso.DISPONIVEL
    assert plataforma.verificar_invariantes() == []


# ---- A3: só cancela cluster confirmado ----


def test_cancela_as_vendas_do_cluster_confirmado_e_registra_a_evidencia():
    plataforma, _ = cenario()
    moderacao = Moderacao(plataforma)

    cancelamentos = moderacao.cancelar_cluster("kbot", confirmado("kbot"))

    assert sorted(c.ingresso for c in cancelamentos) == [1, 2]
    assert plataforma.estoque.ingressos[3].dono == "ana"  # outro cluster não é tocado
    for c in cancelamentos:
        assert c.status == StatusCancelamento.EFETIVADO
        assert c.evidencia and c.evidencia[0].alvo == "kbot"
        assert c.politica == plataforma.politica.model_dump()
    eventos = plataforma.log.do_tipo("cancelamento")
    assert len(eventos) == 2 and all(e.dados["evidencia"] for e in eventos)
    assert plataforma.verificar_invariantes() == []


def test_cluster_so_marcado_nao_e_cancelado_e_a_tentativa_fica_no_log():
    plataforma, _ = cenario()
    recomendacao = Recomendacao(clusters_marcados=["kbot"])

    assert Moderacao(plataforma).cancelar_cluster("kbot", recomendacao) == []

    assert plataforma.estoque.ingressos[1].dono == "bot1"
    [rejeitado] = plataforma.log.do_tipo("cancelamento_rejeitado")
    assert "confirmado" in rejeitado.dados["motivo"]


def test_sem_detector_nao_ha_cancelamento():
    plataforma, _ = cenario()

    assert Moderacao(plataforma).cancelar_cluster("kbot", confirmado("kbot", disponivel=False)) == []

    assert not plataforma.log.do_tipo("cancelamento")
    assert plataforma.log.do_tipo("cancelamento_rejeitado")


# ---- contestação (critério 7) ----


def test_criterio_7_contestacao_reverte_o_cancelamento():
    plataforma, _ = cenario()
    moderacao = Moderacao(plataforma)
    [primeiro, _] = moderacao.cancelar_cluster("kbot", confirmado("kbot"))

    assert moderacao.contestar(primeiro.id, "comprei para minha família")

    assert primeiro.status == StatusCancelamento.REVERTIDO
    assert plataforma.estoque.ingressos[primeiro.ingresso].dono == primeiro.dono
    [contestacao] = plataforma.log.do_tipo("contestacao")
    assert contestacao.dados["cancelamento"] == primeiro.id
    assert contestacao.dados["restaurado"] is True
    assert moderacao.contestacoes() == 1
    assert plataforma.verificar_invariantes() == []


def test_contestacao_procedente_de_ingresso_ja_revendido_fica_registrada():
    plataforma, borda = cenario()
    moderacao = Moderacao(plataforma)
    [primeiro, _] = moderacao.cancelar_cluster("kbot", confirmado("kbot"))
    cadastrar(borda, "bia")
    comprar(plataforma, borda, "bia", primeiro.ingresso)

    assert not moderacao.contestar(primeiro.id, "era meu")

    assert primeiro.status == StatusCancelamento.PROCEDENTE_SEM_RESTAURACAO
    assert plataforma.estoque.ingressos[primeiro.ingresso].dono == "bia"
    [contestacao] = plataforma.log.do_tipo("contestacao")
    assert contestacao.dados["restaurado"] is False


def test_cancelamento_so_pode_ser_contestado_uma_vez():
    plataforma, _ = cenario()
    moderacao = Moderacao(plataforma)
    [primeiro, _] = moderacao.cancelar_cluster("kbot", confirmado("kbot"))
    moderacao.contestar(primeiro.id, "primeira")

    assert not moderacao.contestar(primeiro.id, "segunda")
    assert len(plataforma.log.do_tipo("contestacao")) == 1


def test_contestacao_barrada_pelo_limite_por_conta_nao_gasta_a_contestacao():
    plataforma, borda = cenario(politica(limite_por_conta=1))
    moderacao = Moderacao(plataforma)
    [cancelamento] = moderacao.cancelar_cluster("kana", confirmado("kana"))
    comprar(plataforma, borda, "ana", 4)  # depois do cancelamento, ana volta ao limite

    assert not moderacao.contestar(cancelamento.id, "era meu")

    assert cancelamento.status == StatusCancelamento.EFETIVADO
    assert plataforma.estoque.estado(cancelamento.ingresso) == EstadoIngresso.DISPONIVEL
    [contestacao] = plataforma.log.do_tipo("contestacao")
    assert contestacao.dados["restaurado"] is False
    assert contestacao.dados["motivo"] == LIMITE_POR_CONTA
    assert moderacao.contestacoes() == 0
