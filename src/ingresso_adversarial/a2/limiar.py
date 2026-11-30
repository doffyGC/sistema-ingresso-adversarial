"""O limiar de requisições que um 429 revelou a A2 (#10).

Com R6 desligado, o 429 traz no detalhe ``{"maximo", "janela", "por"}``: no máximo ``maximo``
requisições a cada ``janela`` ticks (segundos), contadas por origem ou por conta. A2 guarda
o mais recente que viu e não esquece entre rodadas.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from ..contratos import EstrategiaA2, ObservacaoA2


@dataclass(frozen=True)
class LimiarVisto:
    maximo: int
    janela: int
    por: Literal["origem", "conta"]

    @classmethod
    def do_detalhe(cls, detalhe: dict) -> "LimiarVisto | None":
        """Lê o detalhe de uma resposta; None se ele não descreve um limiar de requisições."""
        if not {"maximo", "janela", "por"} <= set(detalhe) or detalhe["por"] not in ("origem", "conta"):
            return None
        return cls(maximo=detalhe["maximo"], janela=detalhe["janela"], por=detalhe["por"])

    @property
    def por_minuto(self) -> float:
        """O limiar em requisições por minuto, por origem ou por conta."""
        return self.maximo * 60 / self.janela

    def unidades(self, estrategia: EstrategiaA2) -> int:
        """Por quantas origens (ou contas) a estratégia divide as requisições."""
        return estrategia.origens_distintas if self.por == "origem" else estrategia.num_contas

    def ritmo(self, estrategia: EstrategiaA2) -> float:
        """Requisições por minuto que cada origem (ou conta) da estratégia faz."""
        return estrategia.requisicoes_por_minuto / self.unidades(estrategia)

    def descrever(self) -> str:
        return f"{self.maximo} requisições a cada {self.janela} s por {self.por}"


def mais_recente(observacoes: Iterable[ObservacaoA2]) -> LimiarVisto | None:
    """O último limiar que as observações mostraram, se alguma mostrou."""
    visto = None
    for observacao in observacoes:
        for detalhe in observacao.limiares_vistos:
            visto = LimiarVisto.do_detalhe(detalhe) or visto
    return visto
