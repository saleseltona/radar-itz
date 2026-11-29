"""Coleta segura e honesta: URLs internas recusadas (também após redirecionamento), fonte com link
fora do ar não aparece como acessível, cadastro de fontes validado, erros da API em JSON, trava
atômica do coletor e SQLite em WAL. Hermético: DNS falso, sem rede e sem portas."""
from __future__ import annotations

import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from src import page_collector as pc
from src.database import RadarDatabase
from src.error_monitor import ErrorMonitor
from src.scheduler import ExecutionLockError, execution_lock
from src.url_segura import UrlNaoPublica, _RedirecionamentoConferido, abrir_url_publica, motivo_url_nao_publica
from tests import test_seguranca_web as seg

DNS = {
    "g1.globo.com": ["186.192.81.5"],
    "interno.exemplo": ["10.0.0.7"],
    "misto.exemplo": ["186.192.81.5", "127.0.0.1"],
    "v6.exemplo": ["::ffff:169.254.169.254"],
}


def resolver(host: str):
    if host not in DNS:
        raise OSError("sem DNS")
    return DNS[host]


class TestUrlSegura(unittest.TestCase):
    def test_aceita_publica_e_recusa_interna(self) -> None:
        self.assertEqual(motivo_url_nao_publica("https://g1.globo.com/ma/", resolver), "")
        for url in (
            "http://127.0.0.1/api/stats",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "https://interno.exemplo/x",
            "https://misto.exemplo/x",
            "https://v6.exemplo/x",
            "http://0.0.0.0/",
        ):
            with self.subTest(url=url):
                self.assertIn("rede interna", motivo_url_nao_publica(url, resolver))

    def test_recusa_esquema_porta_credencial_e_dns(self) -> None:
        self.assertTrue(motivo_url_nao_publica("file:///etc/passwd", resolver))
        self.assertTrue(motivo_url_nao_publica("ftp://g1.globo.com/", resolver))
        self.assertTrue(motivo_url_nao_publica("https://g1.globo.com:5432/", resolver))
        self.assertTrue(motivo_url_nao_publica("https://user:senha@g1.globo.com/", resolver))
        self.assertEqual(motivo_url_nao_publica("https://nao-existe.exemplo/", resolver), "Domínio não encontrado")

    def test_abrir_recusa_antes_de_conectar(self) -> None:
        abridor = mock.Mock()
        with self.assertRaises(UrlNaoPublica):
            abrir_url_publica("http://10.1.2.3/", timeout=1, resolver=resolver, abridor=abridor)
        abridor.open.assert_not_called()
        abrir_url_publica("https://g1.globo.com/", timeout=1, resolver=resolver, abridor=abridor)
        abridor.open.assert_called_once()

    def test_redirecionamento_para_rede_interna_e_recusado(self) -> None:
        handler = _RedirecionamentoConferido(resolver)
        req = urllib.request.Request("https://g1.globo.com/")
        with self.assertRaises(UrlNaoPublica):
            handler.redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/latest/")
        novo = handler.redirect_request(req, None, 302, "Found", {}, "https://g1.globo.com/ma/")
        self.assertEqual(novo.full_url, "https://g1.globo.com/ma/")


class TestColetorHonesto(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "c.db")
        self.db.start_execution("EXEC-C", modo="manual")
        self.coletor = pc.PageCollector(self.db, ErrorMonitor(self.db))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_url_interna_nao_e_lida(self) -> None:
        ok, msg, dados = self.coletor.fetch_page("http://127.0.0.1:8000/api/stats", "EXEC-C")
        self.assertFalse(ok)
        self.assertIn("recusado", msg)
        self.assertEqual(dados, {})

    def test_link_fora_do_ar_marca_copia_verificada(self) -> None:
        url = "https://g1.globo.com/ma/noticia"
        self.coletor._verified_corpus = {url: {"url": url, "conteudo_integral": "texto", "fonte_nome": "G1"}}
        with mock.patch.object(pc, "abrir_url_publica", side_effect=urllib.error.URLError("timeout")):
            ok, _, dados = self.coletor.fetch_page(url, "EXEC-C")
        self.assertTrue(ok)
        self.assertEqual(dados["origem"], pc.ORIGEM_COPIA_VERIFICADA)
        self.assertNotIn("origem", self.coletor._verified_corpus[url])


class TestRotasValidadas(unittest.TestCase):
    setUp = seg.TestSegurancaWeb.setUp
    tearDown = seg.TestSegurancaWeb.tearDown
    call = seg.TestSegurancaWeb.call

    def _fonte(self, **campos):
        corpo = dict({"nome": "Portal X", "url": "https://g1.globo.com/ma/", "prioridade": "Alta"}, **campos)
        with mock.patch("src.url_segura._resolver", side_effect=resolver), \
                mock.patch("src.rotas.pautas.SourceManager") as sm:
            sm.validate_url.return_value = True
            sm.return_value.register_new_source.return_value = True
            status, _, body = self.call("POST", "/api/fontes", seg.JSON_HEADERS, corpo)
        return status, body.decode("utf-8")

    def test_cadastro_de_fonte_recusa_url_interna(self) -> None:
        status, body = self._fonte(url="http://169.254.169.254/latest/")
        self.assertEqual(status, 400)
        self.assertIn("rede interna", body)

    def test_cadastro_de_fonte_valida_prioridade_e_tamanho(self) -> None:
        self.assertEqual(self._fonte(prioridade="Urgentíssima")[0], 400)
        status, body = self._fonte(nome="A" * 500, temas="t" * 1000)
        self.assertEqual(status, 201, body)
        import json

        fonte = json.loads(body)["fonte"]
        self.assertEqual(len(fonte["nome"]), 120)
        self.assertEqual(len(fonte["temas"]), 240)

    def test_erro_da_api_sai_em_json(self) -> None:
        status, headers, body = self.call("GET", "/api/nao-existe")
        self.assertEqual(status, 404)
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertIn("erro", body.decode("utf-8"))
        status, headers, _ = self.call("GET", "/static/nao-existe.js")
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("content-type", ""))


class TestTravaESqlite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.trava = Path(self.tmp.name) / "scheduler.lock"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_trava_de_processo_vivo_bloqueia(self) -> None:
        with execution_lock(self.trava):
            with self.assertRaises(ExecutionLockError):
                with execution_lock(self.trava):
                    pass
        self.assertFalse(self.trava.exists())

    def test_trava_orfa_e_descartada(self) -> None:
        self.trava.write_text("999999999", encoding="utf-8")
        with execution_lock(self.trava):
            self.assertEqual(self.trava.read_text(encoding="utf-8"), str(os.getpid()))

    def test_sqlite_em_wal(self) -> None:
        db = RadarDatabase(Path(self.tmp.name) / "w.db")
        with db.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")


if __name__ == "__main__":
    unittest.main()
