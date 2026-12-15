"""Texto do painel para os testes: o HTML mais os scripts de static/painel/ (antes embutidos no HTML)."""
from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
SCRIPTS_PAINEL = ("painel_nucleo.js", "painel_cascata.js", "painel_pncp.js", "painel_acoes.js", "painel_fila.js", "painel_estatisticas.js")


def painel_completo() -> str:
    partes = [(STATIC / "stitch_dashboard.html").read_text(encoding="utf-8")]
    partes += [(STATIC / "painel" / nome).read_text(encoding="utf-8") for nome in SCRIPTS_PAINEL]
    return "\n".join(partes)
