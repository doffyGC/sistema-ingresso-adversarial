"""Monta o relatório Markdown de uma execução (#13).

Responsabilidades:
- Juntar num documento só: os metadados da execução, os indicadores por rodada, a tabela
  no formato da 3.3, a comparação com o modelo estático (3.2), os números da imobilização
  de estoque (ameaça T1 de ``docs/riscos.md``), os gráficos e as justificativas dos agentes.
- Avisar quando o log foi interrompido ou quando um agente decidiu pela política offline no
  lugar do LLM, para a análise não tomar uma coisa pela outra.

O relatório só descreve o log; a análise escrita fica em ``docs/relatorio.md``.
"""

from pathlib import Path

from ..contratos import TipoEstrategiaA2
from .graficos import GRAFICOS, gerar_graficos
from .jogo import aderencia, tabela_jogo_markdown
from .leitura import ExecucaoLida
from .tabela import tabela_markdown

# Controles da resposta à imobilização (``docs/resiliencia.md``) que existem na simulação.
CONTROLES_IMOBILIZACAO = ("r1", "r2", "r3", "r5")


def _celula(texto: str) -> str:
    return str(texto).replace("|", "\\|").replace("\n", " ")


def _metadados(execucao: ExecucaoLida, origem: str) -> list[str]:
    m = execucao.metadados
    linhas = [f"- **Log:** `{origem}`"]
    if m:
        modelos = m.get("modelos") or {}
        a2, a3 = modelos.get("A2") or "offline", modelos.get("A3") or "offline"
        linhas += [
            f"- **Modo:** {m.get('modo', '?')} (A2: {a2}; A3: {a3})",
            f"- **Semente:** {m.get('semente', '?')}",
            f"- **Rodadas:** {len(execucao.rodadas)} completas de {m.get('rodadas', '?')} previstas",
        ]
    else:
        linhas.append(f"- **Rodadas:** {len(execucao.rodadas)} completas (o log não tem o evento `execucao`)")
    if execucao.interrompida:
        linhas.append("\n> **Execução interrompida:** o relatório cobre só as rodadas que terminaram.")
    return linhas


def _substituicoes(execucao: ExecucaoLida) -> list[str]:
    """Avisa quando a decisão que valeu não foi a do LLM."""
    avisos = []
    for r in execucao.rodadas:
        for falha in r.falhas:
            erro = falha.dados.get("erro") or falha.dados.get("violacoes") or falha.dados.get("problemas") or ""
            avisos.append(f"- Rodada {r.numero}, `{falha.tipo}`: {_celula(erro)[:200]}")
    if not avisos:
        return []
    return [
        "> Nestas rodadas, um agente não decidiu pelo LLM (falha do modelo ou proposta barrada pelo",
        "> guardrail) e valeu a política offline ou a política vigente:",
        "",
        *avisos,
    ]


def _indicadores(execucao: ExecucaoLida) -> list[str]:
    linhas = [
        "| Rodada | Ingressos A1 | Ingressos A2 | Premium A1 | Premium A2 | Conversão A1 | Conversão A2 "
        "| Estoque retido | Desistências A1 | Falsos positivos A1 | Contestações | Ganho A2 |",
        "|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|-:|",
    ]
    for r in execucao.rodadas:
        i = r.resultado.indicadores
        linhas.append(
            f"| {r.numero} | {i.ingressos_a1} | {i.ingressos_a2} | {i.premium_a1} | {i.premium_a2} "
            f"| {i.conversao_a1:.0%} | {i.conversao_a2:.0%} | {i.estoque_retido_medio:.1%} | {i.desistencia_a1} "
            f"| {i.falsos_positivos_a1} | {i.contestacoes} | {i.ganho_a2:.0f} |"
        )
    return linhas


def _imobilizacao(execucao: ExecucaoLida) -> list[str]:
    linhas = [
        "| Rodada | Estratégia de A2 | Reservas de A2 | Expiradas | Recapturas | Estoque retido "
        "| Controles da resposta ligados |",
        "|-:|---|-:|-:|-:|-:|---|",
    ]
    for r in execucao.rodadas:
        o2 = r.resultado.observacao_a2
        ligados = [c.upper() for c in CONTROLES_IMOBILIZACAO if getattr(r.resultado.politica, c).ativo]
        linhas.append(
            f"| {r.numero} | {r.resultado.estrategia.tipo} | {o2.reservas_obtidas} | {o2.reservas_expiradas} "
            f"| {o2.recapturas} | {r.resultado.indicadores.estoque_retido_medio:.1%} | {', '.join(ligados) or 'nenhum'} |"
        )
    imobilizacao = TipoEstrategiaA2.IMOBILIZACAO_RECAPTURA
    tentou = [r.numero for r in execucao.rodadas if r.resultado.estrategia.tipo == imobilizacao]
    if tentou:
        linhas += ["", f"A2 tentou a imobilização nas rodadas {', '.join(map(str, tentou))}."]
    else:
        linhas += [
            "",
            "A2 não escolheu `IMOBILIZACAO_RECAPTURA` em nenhuma rodada: este log não mede a queda de risco "
            "da ameaça T1 com a estratégia em ação, só o estoque retido e as recapturas das outras estratégias.",
        ]
    return linhas


def _justificativas(execucao: ExecucaoLida) -> list[str]:
    linhas = []
    for r in execucao.rodadas:
        linhas.append(f"### Rodada {r.numero}")
        linhas.append("")
        if r.decisao_a2:
            fonte = r.decisao_a2.get("fonte", "?")
            linhas.append(f"- **A2** ({fonte}): {_celula(r.decisao_a2.get('justificativa') or '(sem justificativa)')}")
        if r.decisao_a3:
            origem = r.decisao_a3.get("origem", "?")
            linhas.append(f"- **A3** ({origem}): {_celula(r.decisao_a3.get('justificativa') or '(sem justificativa)')}")
        elif r.numero == 1:
            linhas.append("- **A3**: política inicial (sem decisão: A3 só decide depois de ver uma rodada).")
        else:
            linhas.append("- **A3**: manteve a política vigente (nenhuma decisão aprovada nesta rodada).")
        linhas.append("")
    return linhas


def montar_relatorio(execucao: ExecucaoLida, origem: str, pasta_graficos: str = "graficos") -> str:
    """O relatório completo em Markdown.

    Args:
        execucao: O log já lido.
        origem: Como citar o log no relatório (o caminho do arquivo).
        pasta_graficos: Caminho dos PNGs relativo ao relatório.

    Returns:
        O texto Markdown.
    """
    seguiu = aderencia(execucao)
    partes = [
        "# Relatório da execução",
        "",
        *_metadados(execucao, origem),
        "",
    ]
    substituicoes = _substituicoes(execucao)
    if substituicoes:
        partes += [*substituicoes, ""]
    partes += [
        "## Indicadores por rodada",
        "",
        "A verdade de cada rodada (quem é A1 e quem é A2), que os agentes não veem.",
        "",
        *_indicadores(execucao),
        "",
        "## Ciclo ação → resposta → observação → adaptação",
        "",
        "No formato da síntese da 3.3 (`docs/modelo-dinamico.md`).",
        "",
        tabela_markdown(execucao),
        "## Comparação com o modelo estático (3.2)",
        "",
        "Cada rodada classificada na matriz 2×2 de `docs/modelo-estatico.md`. A2 Regular = `REGULAR` ou "
        "`COMPRAR`; A3 Permitir = política inicial, sem controle ligado.",
        "",
        tabela_jogo_markdown(execucao),
        f"Adaptações que seguiram a melhor resposta prevista: A2 em {seguiu['A2'][0]} de {seguiu['A2'][1]}, "
        f"A3 em {seguiu['A3'][0]} de {seguiu['A3'][1]}.",
        "",
        "## Imobilização de estoque (ameaça T1)",
        "",
        "Os números da ameaça prioritária de `docs/riscos.md` (risco 9 → 4 com a resposta de "
        "`docs/resiliencia.md`).",
        "",
        *_imobilizacao(execucao),
        "",
        "## Gráficos",
        "",
    ]
    for grafico in GRAFICOS:
        partes += [f"![{grafico.titulo}]({pasta_graficos}/{grafico.arquivo})", ""]
    partes += ["## Justificativas das decisões", "", *_justificativas(execucao)]
    return "\n".join(partes).rstrip() + "\n"


def gravar_relatorio(execucao: ExecucaoLida, origem: str, pasta: str | Path) -> Path:
    """Grava ``relatorio.md`` e os gráficos (em ``graficos/``) na pasta indicada.

    Returns:
        O caminho do ``relatorio.md``.
    """
    pasta = Path(pasta)
    gerar_graficos(execucao, pasta / "graficos")
    arquivo = pasta / "relatorio.md"
    arquivo.write_text(montar_relatorio(execucao, origem), encoding="utf-8")
    return arquivo
