"""/api/pautas mais leve: campos=painel tira o que o painel não mostra, limite/pagina devolvem
um envelope paginado e o painel desenha os cards aos poucos. Hermético: banco temporário."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import src.web_server as web_server
from src.web_server import CAMPOS_FORA_DO_PAINEL, paginar_lista
from tests.test_arquivar_lote import _pauta
from tests import test_rotas_pesadas as rotas
from tests.painel_fonte import painel_completo


class TestPautasPaginadas(unittest.TestCase):
    # Mesmo handler de teste das rotas pesadas (banco temporário, sem portas).
    setUp_rotas = rotas.TestRotasPesadas.setUp
    tearDown = rotas.TestRotasPesadas.tearDown
    get = rotas.TestRotasPesadas.get

    def setUp(self) -> None:
        self.setUp_rotas()
        self.db.start_execution("EXEC-P", modo="manual")
        for i in range(1, 8):
            self.db.insert_pauta(_pauta(f"P-{i}"), "EXEC-P")

    def _json(self, path: str):
        status, _, body = self.get(path)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_sem_parametros_continua_lista_completa(self) -> None:
        dados = self._json("/api/pautas")
        self.assertIsInstance(dados, list)
        self.assertEqual(len(dados), 7)
        self.assertIn("descricao_detalhada", dados[0])

    def test_campos_painel_tira_o_que_nao_aparece(self) -> None:
        dados = self._json("/api/pautas?campos=painel")
        self.assertEqual(len(dados), 7)
        for campo in CAMPOS_FORA_DO_PAINEL:
            self.assertNotIn(campo, dados[0])
        for campo in ("id_pauta", "titulo_jornalistico", "resumo_3_linhas", "url_original", "evidencias_verificadas"):
            self.assertIn(campo, dados[0])

    def test_campos_painel_traz_chegou_em_em_utc(self) -> None:
        dados = self._json("/api/pautas?campos=painel")
        self.assertRegex(dados[0]["chegou_em"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_chegou_em_utc_converte_hora_do_servidor(self) -> None:
        from datetime import datetime, timezone
        from src.rotas.pautas import chegou_em_utc
        local = datetime(2026, 12, 4, 13, 18, 5)
        esperado = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(chegou_em_utc("2026-12-04T13:18:05"), esperado)
        self.assertEqual(chegou_em_utc("2026-12-04T13:18:05+00:00"), "2026-12-04T13:18:05Z")
        self.assertEqual(chegou_em_utc(""), "")
        self.assertEqual(chegou_em_utc("ontem"), "")

    def test_limite_devolve_envelope(self) -> None:
        dados = self._json("/api/pautas?limite=3&pagina=3")
        self.assertEqual((dados["total"], dados["pagina"], dados["total_paginas"]), (7, 3, 3))
        self.assertEqual(len(dados["items"]), 1)

    def test_paginar_saneia_valores(self) -> None:
        itens = [{"i": i} for i in range(10)]
        self.assertEqual(paginar_lista(itens, "abc", "x")["limite"], 50)
        self.assertEqual(paginar_lista(itens, "-4", "0")["pagina"], 1)
        self.assertEqual(paginar_lista(itens, "99", "4")["pagina"], 3)
        self.assertEqual(paginar_lista(itens, "1", "100000")["limite"], web_server.LIMITE_MAXIMO_PAGINA)
        self.assertEqual(paginar_lista([], "1", "10")["total_paginas"], 1)

    def test_painel_pede_campos_enxutos_e_desenha_aos_poucos(self) -> None:
        html = painel_completo()
        self.assertEqual(html.count("/api/pautas?sort="), html.count("campos=painel"))
        self.assertIn("list.slice(0, limiteCards)", html)
        for campo in CAMPOS_FORA_DO_PAINEL:
            self.assertNotIn(campo, html)


if __name__ == "__main__":
    unittest.main()
