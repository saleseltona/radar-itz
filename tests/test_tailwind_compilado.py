"""Painel sem o CDN do Tailwind: CSS compilado no repositório, CSP só com 'self' para scripts
e o CSS cobrindo as classes do tema usadas no HTML (pega quem esqueceu de gerar de novo)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from src import web_server

RAIZ = Path(__file__).resolve().parent.parent
HTML = (RAIZ / "static" / "stitch_dashboard.html").read_text(encoding="utf-8")
CSS = (RAIZ / "static" / "radar_tailwind.css").read_text(encoding="utf-8")


class TestTailwindCompilado(unittest.TestCase):
    def test_sem_cdn_em_lugar_nenhum(self) -> None:
        for arquivo in ("static/stitch_dashboard.html", "static/sw.js", "src/web_server.py"):
            self.assertNotIn("cdn.tailwindcss.com", (RAIZ / arquivo).read_text(encoding="utf-8"), arquivo)
        self.assertIn('href="/static/radar_tailwind.css', HTML)

    def test_csp_sem_script_de_fora(self) -> None:
        script_src = [d for d in web_server.PAINEL_CSP.split(";") if d.strip().startswith("script-src")][0]
        self.assertEqual(script_src.strip(), "script-src 'self' 'unsafe-inline'")

    def test_css_cobre_as_classes_do_tema(self) -> None:
        tema = ("surface-container", "on-surface", "primary", "font-label", "font-headline", "text-label", "text-headline")
        usadas = set()
        for attr in re.findall(r'class="([^"]+)"', HTML):
            for c in attr.split():
                if any(t in c for t in tema) and not set(c) & set(":/[]${}'`"):
                    usadas.add(c)
        self.assertGreater(len(usadas), 20)
        faltando = sorted(c for c in usadas if not re.search(re.escape("." + c) + r"[{,>:]", CSS))
        self.assertEqual(faltando, [], "Gere o CSS de novo: ver tools/tailwind/README.md")


if __name__ == "__main__":
    unittest.main()
