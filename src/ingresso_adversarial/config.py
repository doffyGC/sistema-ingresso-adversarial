"""Lê os parâmetros iniciais do arquivo config/parametros.toml (D4)."""

import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

from .contratos import PoliticaA3, Setor

# config/parametros.toml fica duas pastas acima deste arquivo (src/ingresso_adversarial/).
ARQUIVO_PADRAO = Path(__file__).parent.parent.parent / "config" / "parametros.toml"


class Simulacao(BaseModel):
    semente: int = 42
    rodadas: int = 5
    duracao_abertura: int = 1800
    compradores_a1: int = 60
    contas_a2_max: int = 10


class Lote(BaseModel):
    quantidade: int = 100
    premium: int = 20
    preco_premium: float = 500.0
    preco_pista: float = 200.0


class PopulacaoA1(BaseModel):
    """Como os compradores legítimos (A1) se comportam (#9). Tempo em ticks."""

    fracao_sem_cartao: float = Field(default=0.15, ge=0.0, le=1.0)  # pesa quando R3 liga
    fracao_ansiosa: float = Field(default=0.2, ge=0.0, le=1.0)  # cadência alta: falso positivo (P3)
    cadencia_normal: int = Field(default=5, ge=1)  # ticks entre duas ações
    cadencia_ansiosa: int = Field(default=1, ge=1)
    chegada_max: int = Field(default=120, ge=0)  # chegam entre o tick 0 e este
    pagar_min: int = Field(default=30, ge=1)  # tempo que cada um leva para pagar
    pagar_max: int = Field(default=900, ge=1)  # acima do TTL = "prazo curto" para ele
    ingressos_min: int = Field(default=1, ge=1)
    ingressos_max: int = Field(default=2, ge=1)
    preferencia_premium: float = Field(default=0.5, ge=0.0, le=1.0)
    tentativas_antes_da_fila: int = Field(default=3, ge=1)
    aceita_oferta: float = Field(default=0.85, ge=0.0, le=1.0)
    # Desistência por atrito
    desistencia_fila: float = Field(default=0.3, ge=0.0, le=1.0)  # em vez de entrar na fila
    desistencia_prazo: float = Field(default=0.5, ge=0.0, le=1.0)  # a reserva expirou antes de pagar
    desistencia_verificacao: float = Field(default=0.7, ge=0.0, le=1.0)  # recusado pela pré-autorização (R3)


class EconomiaA2(BaseModel):
    """O lado econômico de A2 (#10): quanto a revenda paga e quanto custa tentar.

    Os valores são ilustrativos, como no T1. É a condição do 3.3: A2 continua escalando
    enquanto a margem de revenda paga contas, origens, pré-autorizações e contas perdidas.
    """

    revenda_premium: float = Field(default=1200.0, ge=0.0)  # preço no mercado secundário (f8)
    revenda_pista: float = Field(default=260.0, ge=0.0)
    custo_conta: float = Field(default=15.0, ge=0.0)  # criar ou comprar uma conta
    custo_origem: float = Field(default=5.0, ge=0.0)  # cada origem (proxy) usada na rodada
    custo_conta_perdida: float = Field(default=100.0, ge=0.0)  # conta cancelada a posteriori
    # Limites de infraestrutura de A2: o guardrail rejeita estratégias acima deles.
    origens_max: int = Field(default=20, ge=1)
    requisicoes_por_minuto_max: int = Field(default=1200, ge=1)

    # A mesma conta serve à avaliação que A2 faz da própria rodada (a2/avaliacao.py) e ao
    # ganho_a2 dos indicadores, medido pela verdade da rodada (simulacao/indicadores.py).

    def revenda(self, setor: Setor) -> float:
        """Preço de revenda de um ingresso. Setor desconhecido vale como pista, o mais barato."""
        return self.revenda_premium if setor == Setor.PREMIUM else self.revenda_pista

    def receita(self, comprados_por_setor: dict[Setor, int]) -> float:
        return sum(self.revenda(setor) * n for setor, n in comprados_por_setor.items())

    def custo(self, contas: int, origens: int, pre_autorizacao: float, contas_perdidas: int) -> float:
        """O que custou tentar: contas, origens, pré-autorizações e contas perdidas."""
        return (
            self.custo_conta * contas
            + self.custo_origem * origens
            + pre_autorizacao
            + self.custo_conta_perdida * contas_perdidas
        )


class Parametros(BaseModel):
    simulacao: Simulacao = Simulacao()
    lote: Lote = Lote()
    populacao_a1: PopulacaoA1 = PopulacaoA1()
    a2: EconomiaA2 = EconomiaA2()
    politica_inicial: PoliticaA3 = PoliticaA3()


def carregar_parametros(arquivo=ARQUIVO_PADRAO) -> Parametros:
    with open(arquivo, "rb") as f:
        dados = tomllib.load(f)
    return Parametros(**dados)
