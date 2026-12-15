"""Agrupamento do mesmo fato (src/agrupamento.py) e a rota POST /api/pautas/separar."""
from __future__ import annotations

import email.message
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple

import src.web_server as web_server
from src import agrupamento
from src.database import RadarDatabase
from src.web_server import ADMIN_TOKEN_ENV, LimiteTentativas, RadarAPIHandler
from tests.test_arquivar_lote import _pauta


def p(pid, titulo, nota=70, data="2026-12-10", url=None, docs="", rel=""):
    return {"id_pauta": pid, "titulo_jornalistico": titulo, "pontuacao_editorial": nota,
            "data_publicacao": data, "url_original": url or f"https://x.com/{pid}",
            "identificadores_documentos": docs, "id_pauta_relacionada": rel}


class AgruparTest(unittest.TestCase):
    def test_titulos_parecidos_viram_um_grupo_com_lider_de_maior_nota(self):
        g = agrupamento.agrupar([
            p("A", "Prefeitura de Imperatriz anuncia reforma do Mercado Central", 70),
            p("B", "Prefeitura de Imperatriz anuncia a reforma do Mercado Central", 85),
            p("C", "Câmara aprova orçamento de 2027", 90),
        ])
        self.assertEqual(g["A"], {"grupo_fato": "B", "grupo_tamanho": 2})
        self.assertEqual(g["B"]["grupo_fato"], "B")
        self.assertNotIn("C", g)

    def test_mesmo_documento_agrupa(self):
        g = agrupamento.agrupar([p("A", "Contrato da merenda", docs="Contrato nº 12/2026"),
                                 p("B", "Empresa da merenda recebe R$ 2 mi", docs="contrato nº 12/2026")])
        self.assertEqual(g["A"]["grupo_fato"], g["B"]["grupo_fato"])

    def test_mais_de_7_dias_nao_agrupa(self):
        g = agrupamento.agrupar([p("A", "Concurso da prefeitura tem inscrições abertas", data="2026-11-01"),
                                 p("B", "Concurso da prefeitura tem inscrições abertas", data="2026-12-10")])
        self.assertEqual(g, {})

    def test_separada_fica_fora_e_junta_manual_entra(self):
        base = [p("A", "Ponte do Rio Tocantins é interditada", 80),
                p("B", "Ponte do Rio Tocantins é interditada hoje", 70, rel="B"),
                p("C", "Trânsito lento no centro", 60, rel="A")]
        g = agrupamento.agrupar(base)
        self.assertNotIn("B", g)
        self.assertEqual((g["A"]["grupo_fato"], g["C"]["grupo_fato"], g["A"]["grupo_tamanho"]), ("A", "A", 2))
        out = agrupamento.aplicar([dict(x) for x in base])
        self.assertTrue(out[1]["separada"])
        self.assertFalse(out[0]["separada"])

    def test_transitivo(self):
        g = agrupamento.agrupar([
            p("A", "x", url="https://a.com/1"),
            dict(p("B", "y", url="https://b.com/1"), urls_complementares="https://a.com/1"),
            dict(p("C", "z", url="https://c.com/1"), urls_complementares="https://b.com/1"),
        ])
        self.assertEqual(len({v["grupo_fato"] for v in g.values()}), 1)
        self.assertEqual(g["C"]["grupo_tamanho"], 3)


class RotaSepararTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "g.db")
        self.db.start_execution("EXEC-G", modo="manual")
        a = _pauta("G-1"); a["titulo_jornalistico"] = "Prefeitura anuncia reforma do Mercado Central de Imperatriz"
        b = _pauta("G-2"); b["titulo_jornalistico"] = "Prefeitura anuncia a reforma do Mercado Central de Imperatriz"
        for x in (a, b):
            self.db.insert_pauta(x, "EXEC-G")
        self._token = os.environ.pop(ADMIN_TOKEN_ENV, None)
        self._limite = web_server.LIMITE_TENTATIVAS_TOKEN
        web_server.LIMITE_TENTATIVAS_TOKEN = LimiteTentativas()
        case = self

        class _H(RadarAPIHandler):
            @classmethod
            def get_db(cls) -> Any:
                return case.db

            def _apply_request_pautas_arquivadas(self, db: Any) -> int:
                return 0

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self.h = _H

    def tearDown(self) -> None:
        web_server.LIMITE_TENTATIVAS_TOKEN = self._limite
        os.environ.pop(ADMIN_TOKEN_ENV, None)
        if self._token is not None:
            os.environ[ADMIN_TOKEN_ENV] = self._token
        self.tmp.cleanup()

    def req(self, metodo: str, caminho: str, payload: Any = None, headers: Dict[str, str] = None) -> Tuple[int, Any]:
        h = self.h.__new__(self.h)
        h.command, h.path, h.request_version = metodo, caminho, "HTTP/1.1"
        h.requestline = f"{metodo} {caminho} HTTP/1.1"
        h.client_address, h.close_connection, h._headers_buffer = ("203.0.113.7", 0), True, []
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        msg = email.message.Message()
        for k, v in (headers or {}).items():
            msg[k] = v
        msg["Content-Length"] = str(len(body))
        h.headers, h.rfile, h.wfile = msg, io.BytesIO(body), io.BytesIO()
        (h.do_POST if metodo == "POST" else h.do_GET)()
        head, _, resp = h.wfile.getvalue().partition(b"\r\n\r\n")
        return int(head.decode("latin-1").split(" ", 2)[1]), json.loads(resp.decode("utf-8") or "{}")

    def grupos(self):
        _, data = self.req("GET", "/api/pautas?campos=painel")
        return {x["id_pauta"]: x.get("grupo_fato") for x in data}

    def test_separar_e_desfazer(self):
        self.assertEqual(set(self.grupos().values()), {self.grupos()["G-1"]})
        self.assertIsNotNone(self.grupos()["G-1"])
        os.environ[ADMIN_TOKEN_ENV] = "segredo"
        j = {"Content-Type": "application/json"}
        self.assertEqual(self.req("POST", "/api/pautas/separar", {"id_pauta": "G-2"}, j)[0], 401)
        ok = dict(j, **{"X-Radar-Token": "segredo"})
        self.assertEqual(self.req("POST", "/api/pautas/separar", {}, ok)[0], 400)
        self.assertEqual(self.req("POST", "/api/pautas/separar", {"id_pauta": "NAO"}, ok)[0], 404)
        st, data = self.req("POST", "/api/pautas/separar", {"id_pauta": "G-2"}, ok)
        self.assertEqual((st, data["separada"]), (200, True))
        self.assertEqual(self.grupos(), {"G-1": None, "G-2": None})
        self.req("POST", "/api/pautas/separar", {"id_pauta": "G-2", "desfazer": True}, ok)
        self.assertIsNotNone(self.grupos()["G-2"])


if __name__ == "__main__":
    unittest.main()


class SupabaseSepararTest(unittest.TestCase):
    def test_patch_so_se_existir(self):
        from src.supabase_store import SupabaseDatabase

        class C:
            def __init__(self):
                self.patches = []

            def select(self, table, params=None, fetch_all=True, **_):
                return [{"id_pauta": "P-1"}] if params["id_pauta"] == "eq.P-1" else []

            def patch(self, table, filtros, dados):
                self.patches.append((table, filtros, dados))

        db = SupabaseDatabase.__new__(SupabaseDatabase)
        db.client = C()
        self.assertTrue(db.definir_pauta_relacionada("P-1", "P-1"))
        self.assertFalse(db.definir_pauta_relacionada("P-9", "P-9"))
        self.assertEqual(db.client.patches, [("pautas", {"id_pauta": "eq.P-1"}, {"id_pauta_relacionada": "P-1"})])


class PalavrasTest(unittest.TestCase):
    def test_mesmo_fato_com_palavras_diferentes(self):
        g = agrupamento.agrupar([
            p("A", "Mecânico morre prensado por micro-ônibus durante manutenção em Açailândia", 80, "2026-12-11"),
            p("B", "Vídeo: Mecânico morre durante manutenção em micro-ônibus em Açailândia", 70, "2026-12-14"),
        ])
        self.assertEqual(g["B"]["grupo_fato"], "A")

    def test_tema_parecido_nao_e_mesmo_fato(self):
        g = agrupamento.agrupar([
            p("A", "Concurso Unificado Maranhão: confira o passo a passo das inscrições"),
            p("B", "Concurso Unificado do Maranhão é suspenso pelo TCE-MA"),
            p("C", "Maranhão registra queda de 33,3% nos roubos em 2026, aponta Governo"),
            p("D", "Maranhão registra queda de 24,5% nos feminicídios"),
        ])
        self.assertEqual(g, {})
