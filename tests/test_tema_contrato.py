"""Tema dos contratos: palavra inteira na classificação automática e correção feita pela redação."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from src.database import RadarDatabase
from src.pncp_analytics import classify_pncp_contrato
from src.supabase_store import CacheTabelas, SupabaseDatabase, SupabaseRestClient
from tests import test_seguranca_web
from tests.test_supabase_cache import BancoFalso

RAIO_X = "Contratação emergencial para a locação de equipamentos de radiologia (raio-x), incluindo instalação"


def _contrato(ctrl: str = "C-1", objeto: str = RAIO_X) -> Dict[str, Any]:
    return {"numero_controle_pncp": ctrl, "ano_contrato": 2026, "valor_global": 412200.0, "objeto": objeto,
            "fornecedor_nome": "FORNECEDOR", "fornecedor_cnpj": "06158455000116", "unidade_nome": "Secretaria de Saúde",
            "orgao_sigla": "PMI", "data_publicacao": "2026-12-20"}


class TestClassificacao(unittest.TestCase):
    def tema(self, objeto: str, unidade: str = "") -> str:
        return classify_pncp_contrato({"objeto": objeto, "unidade_nome": unidade})

    def test_radiologia_nao_e_radio(self) -> None:
        self.assertEqual(self.tema(RAIO_X, "Secretaria de Saúde"), "Saúde e remédios")

    def test_raio_x_com_instalacao_e_engenharia_continua_saude(self) -> None:
        objeto = "Locação de equipamentos de radiologia (Raio-X), com manutenção predial, obras e engenharia clínica"
        self.assertEqual(self.tema(objeto), "Saúde e remédios")

    def test_radio_continua_publicidade(self) -> None:
        for objeto in ("Veiculação em rádio", "Inserções em rádio, TV e portal", "Emissoras de rádios locais"):
            self.assertEqual(self.tema(objeto), "Publicidade, TV e rádio", objeto)

    def test_fornecimento_nao_e_cimento(self) -> None:
        self.assertNotEqual(self.tema("Fornecimento de instrumentos musicais"), "Obras e engenharia")
        self.assertEqual(self.tema("Aquisição de cimento e tijolo"), "Obras e engenharia")

    def test_plural_e_derivados_continuam(self) -> None:
        self.assertEqual(self.tema("Recapeamento asfáltico de vias"), "Obras e engenharia")
        self.assertEqual(self.tema("Serviços odontológicos"), "Saúde e remédios")


class TestTemaManualSqlite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "tema.db")
        self.db.upsert_pncp_contratos_batch([_contrato()])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_tema_corrigido_vale_na_lista_no_filtro_e_nas_estatisticas(self) -> None:
        feito = self.db.definir_tema_pncp("C-1", "Tecnologia e sistemas")
        self.assertEqual(feito["categoria_tematica"], "Tecnologia e sistemas")
        self.assertTrue(feito["tema_corrigido"])
        self.assertEqual(feito["tema_automatico"], "Saúde e remédios")
        self.assertEqual(self.db.query_pncp_contratos(categoria="Tecnologia e sistemas")["total"], 1)
        self.assertEqual(self.db.query_pncp_contratos(categoria="Saúde e remédios")["total"], 0)
        por = {c["categoria"]: c["contratos"] for c in self.db.get_pncp_estatisticas()["por_categoria"]}
        self.assertEqual(por["Tecnologia e sistemas"], 1)

    def test_sincronizar_de_novo_nao_apaga_o_tema(self) -> None:
        self.db.definir_tema_pncp("C-1", "Tecnologia e sistemas")
        self.db.upsert_pncp_contratos_batch([_contrato(objeto=RAIO_X + " e manutenção")])
        self.assertEqual(self.db.query_pncp_contratos()["items"][0]["categoria_tematica"], "Tecnologia e sistemas")

    def test_vazio_volta_ao_automatico(self) -> None:
        self.db.definir_tema_pncp("C-1", "Tecnologia e sistemas")
        volta = self.db.definir_tema_pncp("C-1", "")
        self.assertEqual(volta["categoria_tematica"], "Saúde e remédios")
        self.assertFalse(volta["tema_corrigido"])

    def test_contrato_inexistente(self) -> None:
        self.assertIsNone(self.db.definir_tema_pncp("X", "Tecnologia e sistemas"))


class TestTemaManualSupabase(unittest.TestCase):
    def banco(self, falso: Any) -> SupabaseDatabase:
        return SupabaseDatabase(SupabaseRestClient("https://p.supabase.co", "chave", transport=falso, cache=CacheTabelas(ttl=60)))

    def test_le_o_tema_gravado(self) -> None:
        falso = BancoFalso()
        falso.tabelas["pncp_contratos"] = [_contrato()]
        falso.tabelas["pncp_temas"] = [{"numero_controle_pncp": "C-1", "categoria": "Tecnologia e sistemas"}]
        item = self.banco(falso).query_pncp_contratos()["items"][0]
        self.assertEqual((item["categoria_tematica"], item["tema_corrigido"]), ("Tecnologia e sistemas", True))

    def test_grava_e_a_lista_ja_mostra(self) -> None:
        falso = BancoFalso()
        falso.tabelas["pncp_contratos"] = [_contrato()]
        db = self.banco(falso)
        db.query_pncp_contratos()
        db.definir_tema_pncp("C-1", "Tecnologia e sistemas")
        self.assertEqual(db.query_pncp_contratos()["items"][0]["categoria_tematica"], "Tecnologia e sistemas")

    def test_sem_a_tabela_os_contratos_abrem_com_tema_automatico(self) -> None:
        falso = BancoFalso()
        falso.tabelas["pncp_contratos"] = [_contrato()]

        def transporte(method: str, url: str, headers: Any, body: Any, timeout: Any) -> Any:
            if "/pncp_temas" in url:
                return 404, {}, json.dumps({"code": "PGRST205", "message": "Could not find the table"}).encode()
            return falso(method, url, headers, body, timeout)

        item = self.banco(transporte).query_pncp_contratos()["items"][0]
        self.assertEqual(item["categoria_tematica"], "Saúde e remédios")


class TestRotaTema(unittest.TestCase):
    setUp = test_seguranca_web.TestSegurancaWeb.setUp
    tearDown = test_seguranca_web.TestSegurancaWeb.tearDown
    call = test_seguranca_web.TestSegurancaWeb.call

    def post(self, corpo: Dict[str, Any], **kw: Any) -> Any:
        return self.call("POST", "/api/pncp/tema", headers={"Content-Type": "application/json"}, payload=corpo, **kw)

    def test_corrige_e_recusa_tema_que_nao_existe(self) -> None:
        self.db.upsert_pncp_contratos_batch([_contrato()])
        status, _, corpo = self.post({"numero_controle_pncp": "C-1", "categoria": "Tecnologia e sistemas"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo)["contrato"]["categoria_tematica"], "Tecnologia e sistemas")
        self.assertEqual(self.post({"numero_controle_pncp": "C-1", "categoria": "Inventado"})[0], 400)
        self.assertEqual(self.post({"categoria": "Combustível"})[0], 400)
        self.assertEqual(self.post({"numero_controle_pncp": "X", "categoria": "Combustível"})[0], 404)

    def test_exige_senha_fora_do_computador_local(self) -> None:
        self.assertIn(self.post({"numero_controle_pncp": "C-1", "categoria": "Combustível"}, client_ip="203.0.113.9")[0], (401, 403))


if __name__ == "__main__":
    unittest.main()
