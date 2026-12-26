"""Prévia do visual novo (/pulso): página servida, só leitura e sem baixar tabelas inteiras."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from src.rotas import pautas, pncp, transparencia
from tests import test_seguranca_web

PULSO = Path(__file__).resolve().parent.parent / "static" / "pulso"
ROTAS_FORA_DAS_TABELAS = {"/api/auto-atualizar"}  # tratada direto em web_server.do_GET


class TestPulsoServidor(unittest.TestCase):
    setUp = test_seguranca_web.TestSegurancaWeb.setUp
    tearDown = test_seguranca_web.TestSegurancaWeb.tearDown
    call = test_seguranca_web.TestSegurancaWeb.call

    def test_pagina_com_politica_de_conteudo_e_painel_intacto(self) -> None:
        for caminho in ("/pulso", "/pulso/", "/pulso?x=1"):
            resposta = self.call("GET", caminho)
            self.assertEqual(resposta[0], 200, caminho)
            self.assertIn("/static/pulso/pulso.js", str(resposta))
            self.assertIn("frame-ancestors 'none'", str(resposta))
        self.assertNotIn("/static/pulso/", str(self.call("GET", "/")))


class TestPulsoArquivos(unittest.TestCase):
    def setUp(self) -> None:
        self.js = (PULSO / "pulso.js").read_text(encoding="utf-8")
        self.html = (PULSO / "index.html").read_text(encoding="utf-8")

    def test_arquivos_citados_existem(self) -> None:
        citados = re.findall(r'/static/pulso/([\w.]+)\?v=\d+', self.html)
        self.assertEqual(sorted(citados), ["pulso.css", "pulso.js"])
        for nome in citados:
            self.assertTrue((PULSO / nome).is_file(), nome)

    def test_so_chama_rotas_de_leitura_que_existem(self) -> None:
        chamadas = set(re.findall(r"'(/api/[a-z/-]+)", self.js))
        existentes = {**pautas.ROTAS_GET, **pncp.ROTAS_GET, **transparencia.ROTAS_GET}
        self.assertTrue(chamadas)
        self.assertEqual(chamadas - set(existentes) - ROTAS_FORA_DAS_TABELAS, set())
        self.assertNotRegex(self.js, r"method\s*:|sendBeacon|XMLHttpRequest")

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
