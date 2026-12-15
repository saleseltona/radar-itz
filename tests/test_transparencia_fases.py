"""Do contrato ao pagamento: fases separadas com fonte e data (src/transparencia_fases.py)."""
from __future__ import annotations

import unittest

from src.transparencia_fases import montar_fases
from tests.painel_fonte import painel_completo


def _resumo(**extra):
    base = {
        "ano_filtro": 2026,
        "meta": {"ultima_atualizacao": "2026-12-15T19:06:21"},
        "pncp_meta": {"ultima_atualizacao": "2026-12-15T17:41:32"},
        "metodologia": {
            "despesa_paga": {"fonte": "Fiorilli Despesas"},
            "contratos_pncp": {"fonte": "API PNCP"},
            "contratos_fiorilli": {"fonte": "Fiorilli Contratos"},
        },
        "despesas": {"dotacao_atualizada": 1000.0, "empenhado": 900.0, "liquidado": 800.0, "pago": 700.0, "tem_dados": True},
        "contratos_comparativo": {"pncp_valor_total": 500.0, "pncp_qtd": 3, "fiorilli_valor_total": 520.0, "fiorilli_qtd": 4},
        "comparabilidade": {"aviso_saldo": "Não é saldo."},
    }
    base.update(extra)
    return base


class TestFases(unittest.TestCase):
    def test_fases_separadas_com_fonte_e_data(self) -> None:
        f = montar_fases(_resumo())
        self.assertEqual([x["fase"] for x in f["execucao"]], ["dotacao", "empenhado", "liquidado", "pago"])
        self.assertEqual([x["pct_dotacao"] for x in f["execucao"]], [100.0, 90.0, 80.0, 70.0])
        self.assertEqual(f["contratado"]["pncp"]["valor"], 500.0)
        self.assertEqual(f["contratado"]["pncp"]["fonte"], "API PNCP")
        self.assertTrue(f["contratado"]["pncp"]["atualizado_em"].endswith("Z"))
        self.assertEqual(f["execucao_fonte"], "Fiorilli Despesas")
        self.assertEqual([p["valor"] for p in f["parados"]], [100.0, 100.0])
        self.assertIn("parcial", f["periodo"])
        self.assertEqual(f["aviso"], "Não é saldo.")

    def test_sem_dados_de_execucao_nao_inventa_zero(self) -> None:
        f = montar_fases(_resumo(despesas={"tem_dados": False}, meta={}, ano_filtro=None))
        self.assertTrue(all(x["valor"] is None for x in f["execucao"]))
        self.assertEqual(f["parados"], [])
        self.assertEqual(f["execucao_atualizado_em"], "")
        self.assertIn("2025 e 2026", f["periodo"])

    def test_painel_desenha_as_fases(self) -> None:
        fonte = painel_completo()
        self.assertIn('id="tr-fases"', fonte)
        self.assertIn("renderTranspFases(d.fases)", fonte)
        with open("static/radar_transp_mobile.js", encoding="utf-8") as fh:
            self.assertIn("htmlFases(d.fases)", fh.read())


if __name__ == "__main__":
    unittest.main()
