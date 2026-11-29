"""Dados e operação: clipping montado do banco quando output/ está vazio, credores sem CPF/CNPJ
sem alerta conclusivo e arquivos gerados fora do repositório. Hermético: banco temporário."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from src.database import RadarDatabase
from src.report_generator import garantir_clipping
from src.transparencia_cross import build_cruzamento_fornecedores
from tests.test_arquivar_lote import _pauta

RAIZ = Path(__file__).resolve().parent.parent


class TestClippingDoBanco(unittest.TestCase):
    def test_monta_quando_nao_existe_e_reaproveita_depois(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = RadarDatabase(Path(tmp) / "t.db")
            db.start_execution("EXEC-1", modo="manual")
            db.insert_pauta(_pauta("P-1"), "EXEC-1")
            saida = Path(tmp) / "out"
            arquivo = garantir_clipping(db, saida)
            self.assertIsNotNone(arquivo)
            texto = arquivo.read_text(encoding="utf-8")
            self.assertIn("# Radar de Pautas de Imperatriz", texto)
            self.assertIn("sem nova varredura", texto)
            arquivo.write_text("já existia", encoding="utf-8")
            self.assertEqual(garantir_clipping(db, saida).read_text(encoding="utf-8"), "já existia")

    def test_banco_fora_do_ar_devolve_none(self) -> None:
        class Quebrado:
            def get_all_pautas(self, **_):
                raise RuntimeError("Supabase fora")

        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(garantir_clipping(Quebrado(), Path(tmp)))


class TestCredorSemDocumento(unittest.TestCase):
    def _forn(self, doc: str, nome: str, pago: float) -> dict:
        return {"ano": 2026, "fornecedor_doc": doc, "fornecedor_nome": nome, "pago": pago, "empenhado": pago}

    def test_sem_documento_nao_vira_alerta_conclusivo(self) -> None:
        forn = [
            self._forn("", "CONSTRUTORA ALFA LTDA", 500000.0),
            self._forn("12345678000199", "Construtora Alfa Ltda", 1000.0),
            self._forn("", "FULANO DE TAL", 300000.0),
            self._forn("", "FOPAG SEMED PMI", 9000000.0),
        ]
        cobertura = {"estado": "COMPLETA", "conclusiva": True}
        res = build_cruzamento_fornecedores([], forn, [], ano=2026, sem_paginacao=True, pncp_cobertura=cobertura)
        por_nome = {r["fornecedor_nome"]: r for r in res["items"]}
        alfa = por_nome["CONSTRUTORA ALFA LTDA"]
        self.assertTrue(alfa["sem_documento"])
        self.assertEqual(alfa["documento_mesmo_nome"], "12345678000199")
        self.assertFalse(alfa["alerta_conclusivo"])
        self.assertIn("12345678000199", alfa["alerta_observacao"])
        self.assertIn("não informa CPF/CNPJ", por_nome["FULANO DE TAL"]["alerta_observacao"])
        self.assertEqual(por_nome["FOPAG SEMED PMI"]["alerta_codigo"], "FOLHA_OU_REPASSE_PUBLICO")
        self.assertEqual(res["sem_documento"]["qtd"], 3)
        self.assertEqual(res["sem_documento"]["pago_fora_folha"], 800000.0)
        self.assertFalse(por_nome["Construtora Alfa Ltda"]["sem_documento"])


class TestArquivosGerados(unittest.TestCase):
    def test_output_e_banco_local_fora_do_git(self) -> None:
        for caminho in ("output/clipping_do_dia.md", "data/radar_imperatriz.db"):
            r = subprocess.run(["git", "check-ignore", "-q", caminho], cwd=RAIZ)
            self.assertEqual(r.returncode, 0, caminho)


if __name__ == "__main__":
    unittest.main()
