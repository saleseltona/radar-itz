"""Rotas pesadas da Transparência: linhas lidas uma vez e guardadas, exports sem recalcular
por página e limite de chamadas por IP. Hermético: banco temporário, sem rede e sem portas."""
from __future__ import annotations

import email.message
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from unittest import mock

import src.web_server as web_server
from src.database import RadarDatabase
from src.transparencia_cross import build_auditoria_dispensas, build_cruzamento_fornecedores
from src.web_server import LimiteChamadas, RadarAPIHandler


def _forn(i: int, ano: int = 2026) -> Dict[str, Any]:
    return {
        "chave_fornecedor": f"{ano}|PMI|{i}",
        "ano": ano,
        "empresa": "PMI",
        "codigo_fornecedor": str(i),
        "fornecedor_doc": f"{10000000000000 + i}",
        "fornecedor_nome": f"Fornecedor {i}",
        "cidade": "Imperatriz",
        "empenhado": 1000.0 * i,
        "liquidado": 900.0 * i,
        "pago": 800.0 * i,
        "atualizado_em": "2026-11-29T10:00:00",
    }


class TestRotasPesadas(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "t.db")
        self.db.upsert_fiorilli_despesas_fornecedores_batch([_forn(i) for i in range(1, 451)])
        web_server.CACHE_RESUMO.invalidar()
        self._limite = web_server.LIMITE_PESADAS
        web_server.LIMITE_PESADAS = LimiteChamadas(maximo=web_server.MAX_PESADAS_POR_IP)
        self._render = os.environ.pop("RENDER", None)
        db = self.db

        class _Handler(RadarAPIHandler):
            @classmethod
            def get_db(cls) -> Any:
                return db

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self.handler_cls = _Handler

    def tearDown(self) -> None:
        web_server.LIMITE_PESADAS = self._limite
        web_server.CACHE_RESUMO.invalidar()
        if self._render is not None:
            os.environ["RENDER"] = self._render
        self.tmp.cleanup()

    def get(self, path: str, ip: str = "203.0.113.7", gzip_ok: bool = False) -> Tuple[int, Dict[str, str], bytes]:
        h = self.handler_cls.__new__(self.handler_cls)
        h.command = "GET"
        h.path = path
        h.request_version = "HTTP/1.1"
        h.requestline = f"GET {path} HTTP/1.1"
        h.client_address = (ip, 0)
        h.close_connection = True
        h._headers_buffer = []
        h.headers = email.message.Message()
        if gzip_ok:
            h.headers["Accept-Encoding"] = "gzip, br"
        h.rfile = io.BytesIO(b"")
        h.wfile = io.BytesIO()
        h.do_GET()
        head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        headers = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:])}
        return int(lines[0].split(" ", 2)[1]), headers, body

    def test_cruzamento_dispensas_e_resumo_leem_o_banco_uma_vez(self) -> None:
        with mock.patch.object(self.db, "get_fiorilli_despesas_fornecedores",
                               wraps=self.db.get_fiorilli_despesas_fornecedores) as forn, \
                mock.patch.object(self.db, "get_effective_pncp_contratos",
                                  wraps=self.db.get_effective_pncp_contratos) as pncp:
            for _ in range(3):
                self.assertEqual(self.get("/api/transparencia/cruzamento?ano=2026")[0], 200)
            self.assertEqual(self.get("/api/transparencia/cruzamento?ano=2026&pagina=2&alerta=TODOS")[0], 200)
            self.assertEqual(self.get("/api/transparencia/export/csv?visao=cruzamento&ano=2026")[0], 200)
        self.assertEqual(forn.call_count, 1)
        self.assertEqual(pncp.call_count, 1)

    def test_gravacao_descarta_as_linhas_guardadas(self) -> None:
        self.get("/api/transparencia/cruzamento?ano=2026")
        self.db.upsert_fiorilli_despesas_fornecedores_batch([_forn(999)])
        web_server.invalidar_cache_transparencia()
        _, _, body = self.get("/api/transparencia/cruzamento?ano=2026&q=Fornecedor%20999")
        self.assertEqual(json.loads(body)["total"], 1)

    def test_export_igual_a_paginas_somadas(self) -> None:
        forn = self.db.get_fiorilli_despesas_fornecedores(ano=2026)
        paginas = []
        pg = 1
        while True:
            res = build_cruzamento_fornecedores([], forn, [], ano=2026, pagina=pg, limite=200)
            paginas.extend(res["items"])
            if pg >= res["total_paginas"]:
                break
            pg += 1
        inteiro = build_cruzamento_fornecedores([], forn, [], ano=2026, sem_paginacao=True)
        self.assertEqual(len(paginas), 450)
        self.assertEqual(inteiro["items"], paginas)
        self.assertEqual(build_auditoria_dispensas([], [], ano=2026, sem_paginacao=True)["items"], [])

    def test_limite_por_ip_nas_rotas_pesadas(self) -> None:
        for i in range(web_server.MAX_PESADAS_POR_IP):
            self.assertEqual(self.get("/api/transparencia/dispensas?ano=2026")[0], 200, i)
        status, headers, body = self.get("/api/transparencia/cruzamento?ano=2026")
        self.assertEqual(status, 429)
        self.assertIn("retry-after", headers)
        self.assertIn("erro", json.loads(body))
        self.assertEqual(self.get("/api/transparencia/cruzamento?ano=2026", ip="198.51.100.1")[0], 200)
        # O resumo (já com cache próprio) e as rotas leves não entram no limite.
        self.assertEqual(self.get("/api/transparencia/resumo?ano=2026")[0], 200)
        self.assertEqual(self.get("/api/pncp/resumo")[0], 200)

    def test_json_compacto_e_gzip_quando_aceito(self) -> None:
        import gzip

        status, headers, body = self.get("/api/transparencia/cruzamento?ano=2026&limite=200", gzip_ok=True)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-encoding"), "gzip")
        self.assertEqual(headers.get("vary"), "Accept-Encoding")
        dados = json.loads(gzip.decompress(body))
        self.assertEqual(len(dados["items"]), 200)
        _, headers2, body2 = self.get("/api/transparencia/cruzamento?ano=2026&limite=200")
        self.assertNotIn("content-encoding", headers2)
        self.assertNotIn(b"\n  ", body2)

    def test_corte_invalido_volta_ao_padrao(self) -> None:
        for corte in ("nan", "inf", "-5"):
            with self.subTest(corte=corte):
                status, _, body = self.get(f"/api/transparencia/cruzamento?ano=2026&corte={corte}")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["corte_sem_pncp"], 100000.0)


if __name__ == "__main__":
    unittest.main()
