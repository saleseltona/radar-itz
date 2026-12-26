"""Pulso, o painel principal: página servida em /, rotas que existem e sem baixar tabelas inteiras."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from src.pncp_analytics import PNCP_CATEGORIAS_ORDEM
from src.rotas import pautas, pncp, transparencia
from tests import test_seguranca_web

PULSO = Path(__file__).resolve().parent.parent / "static" / "pulso"
ROTAS_FORA_DAS_TABELAS = {"/api/auto-atualizar"}  # tratada direto em web_server.do_GET


class TestPulsoServidor(unittest.TestCase):
    setUp = test_seguranca_web.TestSegurancaWeb.setUp
    tearDown = test_seguranca_web.TestSegurancaWeb.tearDown
    call = test_seguranca_web.TestSegurancaWeb.call

    def test_pulso_no_endereco_principal_e_painel_antigo_em_dashboard(self) -> None:
        for caminho in ("/", "/index.html", "/?aba=feed&novas=P-1", "/pulso", "/pulso/", "/pulso?x=1"):
            resposta = self.call("GET", caminho)
            self.assertEqual(resposta[0], 200, caminho)
            self.assertIn("/static/pulso/pulso.js", str(resposta))
            self.assertIn("frame-ancestors 'none'", str(resposta))
        antigo = str(self.call("GET", "/dashboard"))
        self.assertNotIn("/static/pulso/", antigo)
        self.assertIn("/static/painel/", antigo)


class TestPulsoArquivos(unittest.TestCase):
    def setUp(self) -> None:
        self.js = (PULSO / "pulso.js").read_text(encoding="utf-8")
        self.html = (PULSO / "index.html").read_text(encoding="utf-8")

    def test_arquivos_citados_existem(self) -> None:
        citados = re.findall(r'/static/pulso/([\w.]+)\?v=\d+', self.html)
        self.assertEqual(sorted(citados), ["pulso.css", "pulso.js"])
        for nome in citados:
            self.assertTrue((PULSO / nome).is_file(), nome)

    def test_so_chama_rotas_que_existem(self) -> None:
        gravacoes = set(re.findall(r"gravar\('(/api/[a-z/-]+)'", self.js))
        leituras = set(re.findall(r"'(/api/[a-z/-]+)", self.js)) - gravacoes
        gets = {**pautas.ROTAS_GET, **pncp.ROTAS_GET, **transparencia.ROTAS_GET}
        posts = {**pautas.ROTAS_POST, **pncp.ROTAS_POST, **transparencia.ROTAS_POST}
        self.assertEqual(leituras - set(gets) - ROTAS_FORA_DAS_TABELAS, set())
        self.assertEqual(gravacoes - set(posts) - ROTAS_FORA_DAS_TABELAS, set())
        for rota in ("/api/pautas/arquivar-lote", "/api/apuracao/fila", "/api/pncp/tema", "/api/pncp/retificar",
                     "/api/pncp/ignorar", "/api/fontes", "/api/auto-atualizar"):
            self.assertIn(rota, gravacoes)

    def test_temas_iguais_aos_do_servidor(self) -> None:
        lista = re.search(r"var TEMAS = \[(.*?)\];", self.js).group(1)
        self.assertEqual(sorted(re.findall(r"'([^']+)'", lista)), sorted(PNCP_CATEGORIAS_ORDEM))

    def test_app_instalavel_com_senha_avisos_e_atualizacao(self) -> None:
        self.assertIn('rel="manifest"', self.html)
        self.assertIn("apple-touch-icon", self.html)
        for script in ("radar_auth.js", "radar_push.js", "radar_auto.js"):
            self.assertIn("/static/" + script, self.html)
        self.assertLess(self.html.index("radar_auth.js"), self.html.index("pulso.js"))

    def test_abre_sem_internet(self) -> None:
        sw = (PULSO.parent / "sw.js").read_text(encoding="utf-8")
        self.assertIn("'/pulso'", sw)
        self.assertIn("radar-feed-v1", self.js)

    def test_nao_baixa_tabelas_inteiras(self) -> None:
        self.assertNotIn("'/api/pendencias", self.js)
        self.assertNotIn("'/api/pautas/arquivadas", self.js)
        self.assertRegex(self.js, r"/api/pautas\?[^']*campos=painel&limite=\d+")

    def test_toda_ancora_tem_tela(self) -> None:
        telas = set(re.findall(r"(\w+): \[tela\w+, '", self.js))
        ancoras = set(re.findall(r'href="#(\w+)["/]', self.html + self.js)) - {"i"}
        self.assertEqual(ancoras - telas, set())


if __name__ == "__main__":
    unittest.main()
