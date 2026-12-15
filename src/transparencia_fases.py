"""
Do contrato ao pagamento: as fases da despesa, com fonte e data de cada número.

Para a reportagem, "a prefeitura gastou X" pode querer dizer quatro coisas diferentes:

- **contratado**: valor assinado em contrato (PNCP e Fiorilli). Pode ser pago ao longo de anos;
- **empenhado**: dinheiro reservado no orçamento do ano para uma despesa;
- **liquidado**: a prefeitura atestou que recebeu o produto ou o serviço;
- **pago**: o dinheiro saiu do caixa.

`montar_fases(resumo)` lê o que `build_transparencia_resumo` já calculou (sem nova consulta ao
banco) e devolve as fases separadas, cada uma com a fonte e a data da última atualização, mais o
que está "parado" entre uma fase e outra (empenhado sem liquidar, liquidado sem pagar).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

EXPLICACOES = {
    "contratado": "Valor assinado em contrato. Um contrato pode ser pago ao longo de vários anos.",
    "dotacao": "Quanto o orçamento do ano autoriza gastar, já com as alterações.",
    "empenhado": "Dinheiro reservado no orçamento para uma despesa (o primeiro passo do gasto).",
    "liquidado": "A prefeitura atestou que recebeu o produto ou o serviço.",
    "pago": "O dinheiro saiu do caixa da prefeitura.",
}


def _num(v: Any) -> Optional[float]:
    try:
        return round(float(v), 2) if v is not None else None
    except (TypeError, ValueError):
        return None


def utc_iso(valor: Any) -> str:
    """Data gravada sem fuso (hora do servidor; no Render, UTC) em ISO UTC com "Z", para o
    navegador mostrar no horário de quem lê."""
    texto = str(valor or "").strip()
    if not texto:
        return ""
    try:
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return texto
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pct(parte: Optional[float], total: Optional[float]) -> Optional[float]:
    if parte is None or not total:
        return None
    return round(parte * 100.0 / total, 1)


def montar_fases(resumo: Dict[str, Any]) -> Dict[str, Any]:
    desp = resumo.get("despesas") or {}
    cmp = resumo.get("contratos_comparativo") or {}
    met = resumo.get("metodologia") or {}
    meta = resumo.get("meta") or {}
    pncp_meta = resumo.get("pncp_meta") or {}
    ano = resumo.get("ano_filtro")
    periodo = f"Exercício {ano}" + (" (em curso, parcial)" if ano == 2026 else "") if ano else "Exercícios 2025 e 2026 somados"

    fiorilli_em = utc_iso(meta.get("ultima_atualizacao"))
    pncp_em = utc_iso(pncp_meta.get("ultima_atualizacao"))
    fonte_exec = (met.get("despesa_paga") or {}).get("fonte") or "Portal Transparência Fiorilli"

    dot = _num(desp.get("dotacao_atualizada"))
    emp = _num(desp.get("empenhado"))
    liq = _num(desp.get("liquidado"))
    pag = _num(desp.get("pago"))
    tem_exec = bool(desp.get("tem_dados"))

    execucao: List[Dict[str, Any]] = []
    for fase, rotulo, valor in (
        ("dotacao", "Dotação atualizada", dot),
        ("empenhado", "Empenhado", emp),
        ("liquidado", "Liquidado", liq),
        ("pago", "Pago", pag),
    ):
        execucao.append({
            "fase": fase,
            "rotulo": rotulo,
            "valor": valor if tem_exec else None,
            "pct_dotacao": _pct(valor, dot) if tem_exec else None,
            "explicacao": EXPLICACOES[fase],
        })

    parados = []
    if tem_exec and emp is not None and liq is not None:
        parados.append({"rotulo": "Empenhado e ainda não liquidado", "valor": round(max(emp - liq, 0.0), 2)})
    if tem_exec and liq is not None and pag is not None:
        parados.append({"rotulo": "Liquidado e ainda não pago", "valor": round(max(liq - pag, 0.0), 2)})

    return {
        "periodo": periodo,
        "contratado": {
            "explicacao": EXPLICACOES["contratado"],
            "pncp": {
                "valor": _num(cmp.get("pncp_valor_total")),
                "qtd": int(cmp.get("pncp_qtd") or 0),
                "fonte": (met.get("contratos_pncp") or {}).get("fonte") or "API Pública PNCP",
                "atualizado_em": pncp_em,
            },
            "fiorilli": {
                "valor": _num(cmp.get("fiorilli_valor_total")),
                "qtd": int(cmp.get("fiorilli_qtd") or 0),
                "fonte": (met.get("contratos_fiorilli") or {}).get("fonte") or "Portal Transparência Fiorilli",
                "atualizado_em": fiorilli_em,
            },
        },
        "execucao": execucao,
        "execucao_fonte": fonte_exec,
        "execucao_atualizado_em": fiorilli_em,
        "parados": parados,
        "aviso": (resumo.get("comparabilidade") or {}).get("aviso_saldo") or "",
    }
