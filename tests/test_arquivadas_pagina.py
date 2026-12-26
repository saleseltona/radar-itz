"""Lista de arquivadas por página: só a página pedida passa pela triagem (são milhares de pautas)."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from src.rotas import pautas
from tests import test_seguranca_web
from tests.test_fila_apuracao import _pauta


class TestArquivadasPorPagina(unittest.TestCase):
    setUp = test_seguranca_web.TestSegurancaWeb.setUp
    tearDown = test_seguranca_web.TestSegurancaWeb.tearDown
    call = test_seguranca_web.TestSegurancaWeb.call

    def pagina(self, n: int, extra: str = "") -> dict:
        return json.loads(self.call("GET", f"/api/pautas?arquivadas=only&campos=painel&limite=2&pagina={n}{extra}")[2])

    def test_so_a_pagina_pedida_e_classificada(self) -> None:
        self.db.start_execution("E", modo="manual")
        ids = [f"P-{i}" for i in range(7)]
        for pid in ids:
            self.db.insert_pauta(_pauta(pid), "E")
        self.db.arquivar_pautas_lote(ids, "Lida")
        with mock.patch.object(pautas, "classificar_triagem", wraps=pautas.classificar_triagem) as triagem:
            p1 = self.pagina(1)
            self.assertEqual(triagem.call_count, 2)
        self.assertEqual((p1["total"], p1["total_paginas"], len(p1["items"])), (7, 4, 2))
        self.assertIn("triagem", p1["items"][0])
        self.assertIn("escopo", p1["items"][0])
        vistos = [i["id_pauta"] for n in range(1, 5) for i in self.pagina(n)["items"]]
        self.assertEqual(sorted(vistos), ids)


if __name__ == "__main__":
    unittest.main()
