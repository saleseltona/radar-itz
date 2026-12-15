"""Busca em todas as pautas (src/busca_pautas.py) e rota GET /api/pautas/busca."""
from __future__ import annotations

import unittest

import email.message
import io
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Tuple

import src.web_server as web_server
from src import busca_pautas as bp
from src.database import RadarDatabase
from src.web_server import ADMIN_TOKEN_ENV, LimiteTentativas, RadarAPIHandler
from tests.test_arquivar_lote import _pauta


def p(pid, titulo, resumo="", data="2026-12-10", **kw):
    d = {"id_pauta": pid, "titulo_jornalistico": titulo, "resumo_3_linhas": resumo, "data_publicacao": data}
    d.update(kw)
    return d


class BuscaTest(unittest.TestCase):
    def setUp(self):
        self.pautas = [
            p("A", "Licitação da merenda escolar é suspensa", "O TCE suspendeu a licitação.", "2026-12-01"),
            p("B", "Câmara aprova orçamento", "Vereadores discutem merenda escolar", "2026-12-12"),
            p("C", "Obra no Mercado Central", "", "2026-12-14", descricao_detalhada="Contrato nº 45/2026 da reforma",
              arquivada=True),
            p("D", "Nada a ver", "", "2026-12-15", bairros_locais_instituicoes="Vila Lobão"),
        ]

    def ids(self, q):
        return [x["id_pauta"] for x in bp.buscar(self.pautas, q)["itens"]]

    def test_sem_acento_e_todos_os_termos(self):
        self.assertEqual(self.ids("licitacao merenda"), ["A"])
        self.assertEqual(self.ids("MERENDA escolar"), ["A", "B"])  # título vale mais que resumo
        self.assertEqual(self.ids("vila lobao"), ["D"])

    def test_frase_exata(self):
        self.assertEqual(self.ids('"merenda escolar é suspensa"'), ["A"])
        self.assertEqual(self.ids('"escolar merenda"'), [])

    def test_texto_inteiro_e_arquivadas(self):
        r = bp.buscar(self.pautas, "contrato 45/2026")
        self.assertEqual([x["id_pauta"] for x in r["itens"]], ["C"])
        self.assertIn("Contrato nº 45/2026", r["itens"][0]["busca_trecho"])

    def test_vazio_e_limite(self):
        self.assertEqual(bp.buscar(self.pautas, "  ")["total"], 0)
        self.assertEqual(len(bp.buscar(self.pautas * 50, "merenda", limite=5)["itens"]), 5)
        self.assertEqual(bp.buscar(self.pautas * 50, "merenda", limite=5)["total"], 100)


class RotaBuscaTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "b.db")
        self.db.start_execution("EXEC-B", modo="manual")
        for pid, tit in (("G-1", "Reforma do Mercado Central começa"), ("G-2", "Mercado Central fecha para obras")):
            x = _pauta(pid)
            x["titulo_jornalistico"] = tit
            self.db.insert_pauta(x, "EXEC-B")
        self._token = os.environ.pop(ADMIN_TOKEN_ENV, None)
        self._limite = web_server.LIMITE_TENTATIVAS_TOKEN
        web_server.LIMITE_TENTATIVAS_TOKEN = LimiteTentativas()
        case = self

        class _H(RadarAPIHandler):
            @classmethod
            def get_db(cls) -> Any:
                return case.db

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self.h = _H

    def tearDown(self) -> None:
        web_server.LIMITE_TENTATIVAS_TOKEN = self._limite
        if self._token is not None:
            os.environ[ADMIN_TOKEN_ENV] = self._token
        self.tmp.cleanup()

    def req(self, metodo: str, caminho: str) -> Tuple[int, Any]:
        h = self.h.__new__(self.h)
        h.command, h.path, h.request_version = metodo, caminho, "HTTP/1.1"
        h.requestline = f"{metodo} {caminho} HTTP/1.1"
        h.client_address, h.close_connection, h._headers_buffer = ("203.0.113.8", 0), True, []
        msg = email.message.Message()
        msg["Content-Length"] = "0"
        h.headers, h.rfile, h.wfile = msg, io.BytesIO(b""), io.BytesIO()
        h.do_GET()
        head, _, resp = h.wfile.getvalue().partition(b"\r\n\r\n")
        return int(head.decode("latin-1").split(" ", 2)[1]), json.loads(resp.decode("utf-8") or "{}")

    def test_rota_acha_ativas_e_arquivadas(self):
        self.db.arquivar_pautas_lote(["G-2"], "teste")
        st, data = self.req("GET", "/api/pautas/busca?q=mercado%20central")
        self.assertEqual(st, 200)
        self.assertEqual(data["total"], 2)
        arq = {x["id_pauta"]: x["arquivada"] for x in data["itens"]}
        self.assertEqual(arq, {"G-1": False, "G-2": True})
        self.assertNotIn("descricao_detalhada", data["itens"][0])
        self.assertIn("triagem", data["itens"][0])
        self.assertEqual(self.req("GET", "/api/pautas/busca?q=a")[1]["total"], 0)


if __name__ == "__main__":
    unittest.main()
