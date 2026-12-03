"""Gráficos dos indicadores ao longo das rodadas (#13).

Responsabilidades:
- Desenhar, a partir de um log já lido, um PNG por indicador pedido na issue: estoque
  retido, ingressos de A1 × A2, conversão, desistência e falsos positivos.
- Manter a mesma cor para o mesmo agente em todos os gráficos (A1 azul, A2 laranja).

Usa ``matplotlib.figure.Figure`` direto, sem ``pyplot``: não abre janela nem depende de
backend gráfico, então roda em qualquer máquina e nos testes.

As cores vêm de uma paleta categórica validada para daltonismo (a dupla azul e laranja é
distinguível em todas as formas de daltonismo). O laranja tem pouco contraste com o fundo
branco; por isso cada linha leva o rótulo no fim, e o relatório traz a tabela com os números.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, PercentFormatter

from .leitura import ExecucaoLida, Rodada

COR_A1 = "#257de0"
COR_A2 = "#f47230"
COR_PLATAFORMA = "#6a4ce2"

TINTA = "#191919"  # título
TINTA_SECUNDARIA = "#666666"  # eixos, legenda e rótulos
GRADE = "#e7e7e7"
EIXO = "#c2c2c2"

TAMANHO = (6.4, 3.6)  # polegadas
DPI = 150


@dataclass(frozen=True)
class Serie:
    rotulo: str
    cor: str
    valor: Callable[[Rodada], float]


@dataclass(frozen=True)
class Grafico:
    arquivo: str
    titulo: str
    series: tuple[Serie, ...]
    percentual: bool = False


GRAFICOS = (
    Grafico(
        "estoque_retido.png",
        "Estoque retido médio (fração do lote reservada sem pagamento)",
        (Serie("Estoque retido", COR_PLATAFORMA, lambda r: r.resultado.indicadores.estoque_retido_medio),),
        percentual=True,
    ),
    Grafico(
        "ingressos.png",
        "Ingressos comprados: A1 × A2",
        (
            Serie("A1", COR_A1, lambda r: r.resultado.indicadores.ingressos_a1),
            Serie("A2", COR_A2, lambda r: r.resultado.indicadores.ingressos_a2),
        ),
    ),
    Grafico(
        "conversao.png",
        "Conversão reserva → pagamento: A1 × A2",
        (
            Serie("A1", COR_A1, lambda r: r.resultado.indicadores.conversao_a1),
            Serie("A2", COR_A2, lambda r: r.resultado.indicadores.conversao_a2),
        ),
        percentual=True,
    ),
    Grafico(
        "desistencia_a1.png",
        "Desistências de A1",
        (Serie("Desistências", COR_A1, lambda r: r.resultado.indicadores.desistencia_a1),),
    ),
    Grafico(
        "falsos_positivos_a1.png",
        "Falsos positivos sobre A1 (contas legítimas canceladas)",
        (Serie("Falsos positivos", COR_A1, lambda r: r.resultado.indicadores.falsos_positivos_a1),),
    ),
)


def _formatar(valor: float, percentual: bool) -> str:
    return f"{valor:.0%}" if percentual else f"{valor:g}"


def _posicoes_dos_rotulos(valores: list[float], distancia_minima: float) -> list[float]:
    """Afasta verticalmente os rótulos do fim das linhas que ficariam sobrepostos."""
    ordem = sorted(range(len(valores)), key=lambda i: valores[i])
    posicoes = list(valores)
    for anterior, atual in zip(ordem, ordem[1:]):
        if posicoes[atual] - posicoes[anterior] < distancia_minima:
            posicoes[atual] = posicoes[anterior] + distancia_minima
    return posicoes


def desenhar(grafico: Grafico, execucao: ExecucaoLida) -> Figure:
    """Desenha um gráfico de linha do indicador ao longo das rodadas.

    Args:
        grafico: Qual indicador desenhar e como.
        execucao: O log já lido.

    Returns:
        A figura pronta para ``savefig``.
    """
    rodadas = [r.numero for r in execucao.rodadas]
    figura = Figure(figsize=TAMANHO, dpi=DPI, layout="constrained")
    eixo = figura.add_subplot()

    valores_por_serie = [[serie.valor(r) for r in execucao.rodadas] for serie in grafico.series]
    for serie, valores in zip(grafico.series, valores_por_serie):
        # clip_on=False: um ponto no zero ou em 100% aparece inteiro, sem ser cortado pela borda.
        eixo.plot(
            rodadas, valores, color=serie.cor, linewidth=2, marker="o", markersize=6, label=serie.rotulo,
            clip_on=False, zorder=3,
        )
    valores_finais = [valores[-1] if valores else 0.0 for valores in valores_por_serie]

    maximo = max((v for valores in valores_por_serie for v in valores), default=0.0)
    topo = 1.05 if grafico.percentual else max(maximo * 1.15, 1.0)
    eixo.set_ylim(0, topo)

    # Rótulo no fim de cada linha: o valor da última rodada (e o nome, se há mais de uma série).
    if rodadas:
        posicoes = _posicoes_dos_rotulos(valores_finais, distancia_minima=topo * 0.07)
        for serie, valor, y in zip(grafico.series, valores_finais, posicoes):
            texto = _formatar(valor, grafico.percentual)
            if len(grafico.series) > 1:
                texto = f"{serie.rotulo} {texto}"
            eixo.annotate(
                texto, (rodadas[-1], y), xytext=(8, 0), textcoords="offset points",
                va="center", fontsize=9, color=TINTA_SECUNDARIA,
            )
        # Espaço à direita para os rótulos.
        eixo.set_xlim(rodadas[0] - 0.3, rodadas[-1] + 0.8)

    eixo.set_title(grafico.titulo, loc="left", fontsize=11, color=TINTA)
    eixo.set_xlabel("Rodada", fontsize=9, color=TINTA_SECUNDARIA)
    eixo.xaxis.set_major_locator(MaxNLocator(integer=True))
    if grafico.percentual:
        eixo.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
        eixo.yaxis.set_major_formatter(PercentFormatter(xmax=1.0, decimals=0))
    else:
        eixo.yaxis.set_major_locator(MaxNLocator(integer=True))
    eixo.tick_params(colors=TINTA_SECUNDARIA, labelsize=9, length=0)
    eixo.grid(axis="y", color=GRADE, linewidth=0.8)
    eixo.set_axisbelow(True)
    for lado in ("top", "right", "left"):
        eixo.spines[lado].set_visible(False)
    eixo.spines["bottom"].set_color(EIXO)

    if len(grafico.series) > 1:
        # Na linha do título, à direita: fora da área do gráfico, para não cobrir nenhuma linha.
        eixo.legend(
            loc="lower right", bbox_to_anchor=(1.0, 1.0), borderaxespad=0.2, frameon=False, fontsize=9,
            labelcolor=TINTA_SECUNDARIA, ncols=len(grafico.series),
        )
    return figura


def gerar_graficos(execucao: ExecucaoLida, pasta: str | Path) -> list[Path]:
    """Grava um PNG por indicador na pasta indicada.

    Args:
        execucao: O log já lido.
        pasta: Onde gravar; é criada se não existir.

    Returns:
        Os caminhos dos arquivos gravados, na ordem de ``GRAFICOS``.
    """
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    arquivos = []
    for grafico in GRAFICOS:
        arquivo = pasta / grafico.arquivo
        desenhar(grafico, execucao).savefig(arquivo)
        arquivos.append(arquivo)
    return arquivos
