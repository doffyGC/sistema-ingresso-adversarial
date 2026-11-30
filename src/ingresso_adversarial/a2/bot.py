"""Bot executor de A2 (#10): transforma a ``EstrategiaA2`` da rodada em requisições.

D1 (opção A): o agente decide a **estratégia** uma vez por rodada; este bot, determinístico,
executa as **requisições** tick a tick. Ele segue o formato ``Participante`` da rodada (#9):
só recebe a ``BordaObservada`` e só lê ``RespostaBorda``. Não enxerga o estoque, as contas de
A1 nem o motivo interno de uma rejeição.

Dentro da abertura, o bot reage ao que as respostas mostram, como um script faria:

- o 429 barra a origem até o próximo tick (com R6 ligado, a recusa genérica também, e a conta
  recusada espera cada vez mais, porque a recusa pode ser um limite que não vai vagar);
- ``LIMITE_INGRESSOS`` ensina o limite por conta (o detalhe traz o número);
- ``LIMITE_RESERVAS`` ensina que existe um teto de reservas ativas (R2), por conta ou cluster;
- uma reserva que expira devolve o ingresso num instante que o bot conhece (PE3): quem
  monitora a disponibilidade tenta reservá-lo de novo na hora;
- um pagamento recusado sem motivo (R6) é tentado de novo poucas vezes, com espera crescente,
  e o ingresso dele não volta aos alvos: a recusa pode querer dizer que a reserva já não vale.

O que muda **entre** rodadas é a estratégia, e quem a escolhe é o agente.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from ..contratos import Categoria, EstrategiaA2, RespostaBorda, Setor
from .repertorio import REPERTORIO

NUNCA = 10**9
LIMITE_ANUNCIADO = 4  # regra anunciada (D5): 4 ingressos por conta
MARGEM_PAGAMENTO = 30  # quem retém paga a fração escolhida 30 ticks antes do prazo
INTERVALO_BUSCA = 20  # sem monitorar, volta a olhar a disponibilidade vazia a cada 20 ticks
INTERVALO_FILA = 15  # cada conta na fila confere se chegou oferta a cada 15 ticks
VALIDADE_LISTA = 2  # ticks em que a lista de disponíveis ainda serve
ESPERA = 10  # depois de uma recusa que não diz o motivo, a conta espera 10 ticks...
ESPERA_MAXIMA = 320  # ...e o dobro a cada recusa seguida, até este teto
TENTATIVAS_PAGAMENTO = 3  # pagamento recusado sem motivo: tenta no máximo isto e desiste

BARRADA = {Categoria.LIMITE_REQUISICOES, Categoria.REJEITADA}  # a origem não insiste neste tick


class Borda(Protocol):
    """O que o bot usa da Borda que a rodada lhe entrega (a ``BordaObservada`` da #9)."""

    def cadastrar(self, conta: str, cluster: str, cartao: bool, origem: str | None = None) -> RespostaBorda: ...
    def ver_disponiveis(self, conta: str, origem: str | None = None) -> RespostaBorda: ...
    def reservar(self, conta: str, ingresso_id: int, chave: str | None = None, origem: str | None = None) -> RespostaBorda: ...
    def consultar_reserva(self, conta: str, reserva_id: str, origem: str | None = None) -> RespostaBorda: ...
    def iniciar_pagamento(self, conta: str, reserva_id: str, chave: str | None = None, origem: str | None = None) -> RespostaBorda: ...
    def pagar(self, conta: str, reserva_id: str, chave: str | None = None, origem: str | None = None) -> RespostaBorda: ...
    def entrar_fila(self, conta: str, origem: str | None = None) -> RespostaBorda: ...
    def consultar_fila(self, conta: str, origem: str | None = None) -> RespostaBorda: ...
    def responder_oferta(
        self, conta: str, ingresso_id: int, aceitar: bool, chave: str | None = None, origem: str | None = None
    ) -> RespostaBorda: ...


class Identidades(Protocol):
    """De onde o bot tira ids de conta e de cluster (a ``IdentidadesA2`` da #9)."""

    def nova_conta(self) -> str: ...
    def novo_cluster(self) -> str: ...


@dataclass
class ReservaDoBot:
    id: str
    conta: str
    ingresso: int
    expira_em: int  # prazo que a Borda informou
    pagar: bool  # está na fração que o bot paga
    pagar_em: int
    iniciou: bool = False  # iniciou o pagamento (o R4, se existir, prorroga uma vez)
    nao_iniciar: bool = False
    conferir: bool = False  # o prazo passou depois de iniciar: confere se foi prorrogada
    conferida: bool = False
    recusas_pagamento: int = 0  # pagamentos recusados sem motivo (R6)


class BotA2:
    def __init__(self, estrategia: EstrategiaA2):
        self.estrategia = estrategia
        self.entrada = REPERTORIO[estrategia.tipo]
        self.taxa = estrategia.requisicoes_por_minuto / 60  # requisições por tick
        self.orcamento = 0.0
        self.origens = [f"ip{n:03d}" for n in range(estrategia.origens_distintas)]
        self.vez_origem = 0
        self.vez_conta = 0
        self.barradas: set[str] = set()  # origens barradas neste tick
        self.tick = 0
        self.pedidos = 0  # numera as chaves de idempotência

        self.contas: list[str] = []
        self.por_cadastrar: list[tuple[str, str]] = []  # (conta, cluster) que levaram 429 no cadastro
        self.cluster: dict[str, str] = {}
        self.reservas: dict[str, ReservaDoBot] = {}  # reservas que o bot acredita estarem ativas
        self.compradas: Counter = Counter()  # conta -> ingressos pagos
        self.espera_conta: dict[str, int] = {}  # conta -> tick a partir do qual volta a reservar
        self.recusas_seguidas: Counter = Counter()  # conta -> recusas genéricas (R6) seguidas ao reservar

        # O que aprendeu nesta abertura, só pelas respostas
        self.limite_por_conta = LIMITE_ANUNCIADO
        self.max_ativas_conta: int | None = None  # R2 por conta
        self.max_ativas_cluster: int | None = None  # R2 por cluster

        # Disponibilidade
        self.vistos: list[dict] = []
        self.visto_em = -NUNCA
        self.proxima_busca = 0
        self.alvos: list[int] = []  # ingressos do bot que expiraram e voltam agora (PE3)

        # Fila de espera
        self.na_fila: set[str] = set()
        self.proxima_consulta: dict[str, int] = {}
        self.espera_fila: dict[str, int] = {}
        self.ofertas: list[tuple[str, int]] = []  # (conta, ingresso)

        # Fração paga
        self.obtidas = 0
        self.marcadas_para_pagar = 0

    # ------------------------------------------------------------------
    # Formato Participante (#9)
    # ------------------------------------------------------------------

    def cadastrar(self, borda: Borda, identidades: Identidades) -> None:
        clusters = [identidades.novo_cluster() for _ in range(self.estrategia.clusters_distintos)]
        for n in range(self.estrategia.num_contas):
            conta = identidades.nova_conta()
            self.cadastrar_conta(borda, conta, clusters[n % len(clusters)], self.origens[n % len(self.origens)])

    def agir(self, tick: int, borda: Borda) -> None:
        self.tick = tick
        self.orcamento = min(self.orcamento + self.taxa, max(1.0, self.taxa))
        self.barradas = set()
        self.atualizar()
        while self.orcamento >= 1:
            origem = self.proxima_origem()
            if origem is None or not self.uma_requisicao(borda, origem):
                return
            self.orcamento -= 1

    # ------------------------------------------------------------------
    # Escolha da próxima requisição
    # ------------------------------------------------------------------

    def uma_requisicao(self, borda: Borda, origem: str) -> bool:
        """Faz a requisição mais urgente. Devolve False se não há nada a fazer agora."""
        if self.por_cadastrar:
            conta, cluster = self.por_cadastrar.pop(0)
            self.cadastrar_conta(borda, conta, cluster, origem)
            return True

        for r in list(self.reservas.values()):
            if r.conferir:
                self.conferir(borda, r, origem)
                return True
        for r in list(self.reservas.values()):
            if r.pagar and self.tick >= r.pagar_em:
                self.pagar(borda, r, origem)
                return True
        if self.entrada.reter:
            for r in list(self.reservas.values()):
                if not r.iniciou and not r.nao_iniciar:
                    self.iniciar(borda, r, origem)
                    return True

        if self.ofertas:
            conta, ingresso = self.ofertas.pop(0)
            self.responder_oferta(borda, conta, ingresso, origem)
            return True
        if self.estrategia.entrar_fila:
            for conta in self.contas:
                if conta not in self.na_fila and self.espera_fila.get(conta, 0) <= self.tick and self.tem_vaga(conta):
                    self.entrar_fila(borda, conta, origem)
                    return True
            for conta in sorted(self.na_fila, key=self.contas.index):
                if self.proxima_consulta.get(conta, 0) <= self.tick:
                    self.consultar_fila(borda, conta, origem)
                    return True

        conta = self.conta_com_vaga()
        if conta is None:
            return False
        if self.alvos:
            self.reservar(borda, conta, self.alvos.pop(0), origem, alvo=True)
            return True
        # A lista vale por alguns ticks, ou até a próxima requisição de quem é devagar.
        validade = max(VALIDADE_LISTA, 2 / self.taxa)
        if self.vistos and self.tick - self.visto_em < validade:
            self.reservar(borda, conta, self.vistos.pop(0)["id"], origem, alvo=False)
            return True
        if self.tick >= self.proxima_busca:
            self.ver_disponiveis(borda, conta, origem)
            return True
        return False

    def atualizar(self) -> None:
        """Começo do tick: o que o bot sabe que expirou pelo prazo que recebeu."""
        for r in list(self.reservas.values()):
            if self.tick < r.expira_em or r.conferir:
                continue
            if r.iniciou and not r.conferida:
                r.conferir = True  # pode ter sido prorrogada (R4): pergunta antes de desistir
                continue
            self.perder(r)

    def perder(self, r: ReservaDoBot) -> None:
        del self.reservas[r.id]
        # PE3: o ingresso volta agora, e o bot sabe qual é. Quem monitora tenta de novo, a não
        # ser que o pagamento dele já tenha sido recusado: reservar de novo só repetiria a recusa.
        if self.estrategia.monitorar_disponibilidade and r.recusas_pagamento == 0:
            self.alvos.append(r.ingresso)

    # ------------------------------------------------------------------
    # Contas, origens e o que o bot aprendeu
    # ------------------------------------------------------------------

    def proxima_origem(self) -> str | None:
        for _ in range(len(self.origens)):
            origem = self.origens[self.vez_origem % len(self.origens)]
            self.vez_origem += 1
            if origem not in self.barradas:
                return origem
        return None

    def ativas(self, conta: str) -> int:
        return sum(1 for r in self.reservas.values() if r.conta == conta)

    def ativas_do_cluster(self, cluster: str) -> int:
        return sum(1 for r in self.reservas.values() if self.cluster[r.conta] == cluster)

    def tem_vaga(self, conta: str) -> bool:
        ativas = self.ativas(conta)
        if ativas + self.compradas[conta] >= self.limite_por_conta:
            return False
        teto = self.entrada.ativas_por_conta or self.limite_por_conta
        if self.max_ativas_conta is not None:
            teto = min(teto, self.max_ativas_conta)
        if ativas >= teto:
            return False
        if self.max_ativas_cluster is not None and self.ativas_do_cluster(self.cluster[conta]) >= self.max_ativas_cluster:
            return False
        return True

    def conta_com_vaga(self) -> str | None:
        """Próxima conta (em rodízio) que pode reservar agora."""
        for n in range(len(self.contas)):
            conta = self.contas[(self.vez_conta + n) % len(self.contas)]
            if self.espera_conta.get(conta, 0) <= self.tick and self.tem_vaga(conta):
                self.vez_conta = (self.vez_conta + n + 1) % len(self.contas)
                return conta
        return None

    def chave(self, prefixo: str) -> str:
        self.pedidos += 1
        return f"{prefixo}-{self.pedidos}"

    def barrou(self, resposta: RespostaBorda, origem: str) -> bool:
        if resposta.categoria in BARRADA:
            self.barradas.add(origem)
            return True
        return False

    # ------------------------------------------------------------------
    # Requisições
    # ------------------------------------------------------------------

    def cadastrar_conta(self, borda: Borda, conta: str, cluster: str, origem: str) -> None:
        resposta = borda.cadastrar(conta, cluster, True, origem=origem)
        if resposta.ok or resposta.categoria == Categoria.ERRO:  # ERRO = já cadastrada
            self.contas.append(conta)
            self.cluster[conta] = cluster
        else:
            self.barrou(resposta, origem)
            self.por_cadastrar.append((conta, cluster))

    def ver_disponiveis(self, borda: Borda, conta: str, origem: str) -> None:
        resposta = borda.ver_disponiveis(conta, origem=origem)
        if not resposta.ok:
            self.barrou(resposta, origem)
            return
        ingressos = resposta.dados.get("ingressos", [])
        # O premium primeiro: é o que A2 revende com margem.
        self.vistos = sorted(ingressos, key=lambda i: (i["setor"] != Setor.PREMIUM, i["id"]))
        self.visto_em = self.tick
        if not ingressos:
            self.proxima_busca = self.tick + (1 if self.estrategia.monitorar_disponibilidade else INTERVALO_BUSCA)

    def reservar(self, borda: Borda, conta: str, ingresso: int, origem: str, alvo: bool) -> None:
        resposta = borda.reservar(conta, ingresso, chave=self.chave(f"r-{conta}"), origem=origem)
        if resposta.ok:
            self.recusas_seguidas[conta] = 0
            self.registrar_reserva(conta, resposta)
            return
        devolver = True
        categoria = resposta.categoria
        if categoria == Categoria.INDISPONIVEL:
            devolver = False  # alguém pegou antes, ou foi para a fila (R1)
        elif categoria == Categoria.LIMITE_INGRESSOS:
            self.limite_por_conta = resposta.detalhe.get("limite_por_conta", self.limite_por_conta)
            prazos = [r.expira_em for r in self.reservas.values() if r.conta == conta]
            self.espera_conta[conta] = min(prazos) if prazos else NUNCA
        elif categoria == Categoria.LIMITE_RESERVAS:
            ativas = self.ativas(conta)
            if ativas > 0:  # já tinha reserva: o teto é por conta
                self.max_ativas_conta = min(self.max_ativas_conta or ativas, ativas)
            else:  # não tinha nenhuma: o teto é do cluster
                ativas_cluster = max(1, self.ativas_do_cluster(self.cluster[conta]))
                self.max_ativas_cluster = min(self.max_ativas_cluster or ativas_cluster, ativas_cluster)
            self.espera_conta[conta] = self.tick + 1
        elif categoria == Categoria.LIMITE_REQUISICOES:
            self.barradas.add(origem)
        elif categoria == Categoria.REJEITADA:
            # R6: não diz o motivo. Pode ser um 429 passageiro ou um limite que não vai vagar
            # (o limite por conta também chega assim). A espera dobra a cada recusa seguida.
            self.barradas.add(origem)
            self.recusas_seguidas[conta] += 1
            espera = min(ESPERA * 2 ** (self.recusas_seguidas[conta] - 1), ESPERA_MAXIMA)
            self.espera_conta[conta] = self.tick + espera
        else:
            self.espera_conta[conta] = self.tick + ESPERA
        if not devolver:
            return
        if alvo:
            self.alvos.insert(0, ingresso)
        else:
            self.vistos.insert(0, {"id": ingresso})

    def registrar_reserva(self, conta: str, resposta: RespostaBorda) -> None:
        d = resposta.dados
        self.obtidas += 1
        pagar = self.marcadas_para_pagar + 1 <= self.estrategia.fracao_pagamento * self.obtidas + 1e-9
        if pagar:
            self.marcadas_para_pagar += 1
        pagar_em = max(self.tick, d["expira_em"] - MARGEM_PAGAMENTO) if self.entrada.reter else self.tick
        self.reservas[d["reserva_id"]] = ReservaDoBot(
            id=d["reserva_id"], conta=conta, ingresso=d["ingresso_id"], expira_em=d["expira_em"], pagar=pagar, pagar_em=pagar_em
        )

    def pagar(self, borda: Borda, r: ReservaDoBot, origem: str) -> None:
        resposta = borda.pagar(r.conta, r.id, chave=f"pg-{r.id}", origem=origem)
        if resposta.ok:
            del self.reservas[r.id]
            self.compradas[r.conta] += 1
        elif resposta.categoria == Categoria.LIMITE_REQUISICOES:
            self.barradas.add(origem)
            r.pagar_em = self.tick + 1  # o 429 só pede para esperar; a reserva continua (mesma chave)
        elif resposta.categoria == Categoria.REJEITADA:
            # R6: a recusa não diz se foi um 429 ou se a reserva já não vale. Tenta de novo
            # poucas vezes, com espera crescente, em vez de gastar o orçamento a cada tick.
            self.barradas.add(origem)
            r.recusas_pagamento += 1
            if r.recusas_pagamento >= TENTATIVAS_PAGAMENTO:
                del self.reservas[r.id]
            else:
                r.pagar_em = self.tick + ESPERA * 2 ** (r.recusas_pagamento - 1)
        else:
            del self.reservas[r.id]  # a reserva não está mais ativa

    def iniciar(self, borda: Borda, r: ReservaDoBot, origem: str) -> None:
        resposta = borda.iniciar_pagamento(r.conta, r.id, chave=f"ini-{r.id}", origem=origem)
        if resposta.ok:
            r.iniciou = True
        elif resposta.categoria != Categoria.LIMITE_REQUISICOES:
            r.nao_iniciar = True
            self.barrou(resposta, origem)
        else:
            self.barradas.add(origem)

    def conferir(self, borda: Borda, r: ReservaDoBot, origem: str) -> None:
        resposta = borda.consultar_reserva(r.conta, r.id, origem=origem)
        if self.barrou(resposta, origem):
            return
        r.conferir = False
        r.conferida = True
        if resposta.ok and resposta.dados["status"] == "ATIVA" and resposta.dados["expira_em"] > self.tick:
            r.expira_em = resposta.dados["expira_em"]  # foi prorrogada: segura mais um pouco
            if r.pagar:
                r.pagar_em = max(self.tick, r.expira_em - MARGEM_PAGAMENTO)
        else:
            self.perder(r)

    def entrar_fila(self, borda: Borda, conta: str, origem: str) -> None:
        resposta = borda.entrar_fila(conta, origem=origem)
        if resposta.ok or resposta.categoria == Categoria.ERRO:  # ERRO = já está na fila
            self.na_fila.add(conta)
            self.proxima_consulta[conta] = self.tick + INTERVALO_FILA
            return
        self.barrou(resposta, origem)
        if resposta.categoria != Categoria.LIMITE_REQUISICOES:  # o 429 só pede para tentar depois
            self.espera_fila[conta] = self.tick + ESPERA

    def consultar_fila(self, borda: Borda, conta: str, origem: str) -> None:
        resposta = borda.consultar_fila(conta, origem=origem)
        if self.barrou(resposta, origem):
            return
        self.proxima_consulta[conta] = self.tick + INTERVALO_FILA
        if not resposta.ok:
            return
        oferta = resposta.dados.get("oferta")
        if oferta is not None:
            self.ofertas.append((conta, oferta["ingresso_id"]))
        elif resposta.dados.get("posicao") is None:
            self.na_fila.discard(conta)  # saiu da fila (a oferta venceu antes de ele ver)

    def responder_oferta(self, borda: Borda, conta: str, ingresso: int, origem: str) -> None:
        aceitar = self.tem_vaga(conta)
        resposta = borda.responder_oferta(conta, ingresso, aceitar, chave=self.chave(f"of-{conta}"), origem=origem)
        if resposta.categoria == Categoria.LIMITE_REQUISICOES:
            self.barradas.add(origem)
            self.ofertas.insert(0, (conta, ingresso))  # a oferta ainda vale: responde depois
            return
        self.na_fila.discard(conta)  # quem responde sai da fila
        if resposta.ok and "reserva_id" in resposta.dados:
            self.registrar_reserva(conta, resposta)
