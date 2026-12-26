"""
Fila de apuração e rascunho de matéria: regras (src/fila_apuracao.py), SQLite, Supabase (cliente
falso) e rotas HTTP. Herméticos: banco temporário, sem portas e sem rede.
"""
from __future__ import annotations

import email.message
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import src.web_server as web_server
from src import fila_apuracao
from src.database import RadarDatabase
from src.supabase_store import SupabaseDatabase
from src.web_server import ADMIN_TOKEN_ENV, LimiteTentativas, RadarAPIHandler
from tests.painel_fonte import painel_completo

JSON = {"Content-Type": "application/json"}


def _pauta(pid: str, **extra: Any) -> Dict[str, Any]:
    base = {
        "id_pauta": pid, "prioridade": "Alta", "pontuacao_editorial": 80,
        "justificativa_pontuacao": "x", "categoria": "Pautas de serviço público", "tema_especifico": "Cidade",
        "titulo_jornalistico": f"Obra parada na rua {pid}", "titulo_normalizado": f"obra {pid.lower()}",
        "resumo_3_linhas": "A obra está parada há dois meses.", "descricao_detalhada": "d",
        "fonte_principal": "PMI", "url_original": f"https://imperatriz.ma.gov.br/{pid.lower()}",
        "veiculo_instituicao": "Secretaria de Infraestrutura", "data_publicacao": "2026-12-10",
        "data_acontecimento": "2026-12-10", "evidencias_verificadas": "Foto da obra | Contrato 12/2026",
        "angulo_jornalistico": "Quem paga pela demora", "publico_afetado": "p", "bairros_locais_instituicoes": "Centro",
        "formato_sugerido": "Matéria", "nivel_verificacao": "Parcialmente confirmado",
        "situacao_editorial": "Pauta Inédita", "informacoes_pendentes": "Prazo de retomada",
        "proxima_acao_recomendada": "Pedir cronograma à Sinfra",
    }
    base.update(extra)
    return base


class TestRegras(unittest.TestCase):
    def test_status_valido(self) -> None:
        self.assertEqual(fila_apuracao.status_valido("na fila"), "Na fila")
        self.assertEqual(fila_apuracao.status_valido("EM APURAÇÃO"), "Em apuração")
        self.assertEqual(fila_apuracao.status_valido(""), fila_apuracao.STATUS_AUTOMATICO)
        self.assertIsNone(fila_apuracao.status_valido("qualquer"))

    def test_campos_editados_so_os_permitidos_e_cortados(self) -> None:
        c = fila_apuracao.campos_editados({"proxima_acao": " x ", "status_apuracao": "hack", "documento_necessario": "a" * 900})
        self.assertEqual(set(c), {"proxima_acao", "documento_necessario"})
        self.assertEqual(c["proxima_acao"], "x")
        self.assertEqual(len(c["documento_necessario"]), fila_apuracao.LIMITE_CAMPO)

    def test_rascunho_tem_secoes_e_troca_textos_padrao(self) -> None:
        pend = {"questao_pendente": "Prazo de retomada", "documento_necessario": "Certidões oficiais e relatórios de medição",
                "instituicao_ou_pessoa_a_consultar": "Sinfra e construtora", "proxima_acao": ""}
        r = fila_apuracao.montar_rascunho(_pauta("P-1"), pend, [{"fonte_principal": "Blog X", "url_original": "https://x.com/a", "titulo_jornalistico": "T"}])
        t = r["texto"]
        self.assertTrue(t.startswith("# Obra parada na rua P-1"))
        for trecho in ("## O que se sabe", "- Foto da obra", "- Contrato 12/2026", "## O que falta apurar",
                       "Documento a pedir: a definir", "Quem procurar (inclusive o contraditório): Sinfra e construtora",
                       "Próximo passo: Pedir cronograma à Sinfra", "## Fontes", "https://imperatriz.ma.gov.br/p-1",
                       "- Blog X: https://x.com/a"):
            self.assertIn(trecho, t)
        self.assertNotIn("Certidões oficiais", t)

    def test_lide_sem_repetir_titulo_nem_chamada_de_rede(self) -> None:
        p = _pauta("P-2", titulo_jornalistico="Asfalto da BR-010 vira assunto.",
                   descricao_detalhada="Asfalto da BR-010 vira assunto.\n\nVídeo mostra a obra do DNIT.\n\nSiga a página @x e fique ligado!",
                   angulo_jornalistico="Apuração local sobre 'x' com checagem", veiculo_instituicao="@x")
        t = fila_apuracao.montar_rascunho(p, {"instituicao_ou_pessoa_a_consultar": "@x"})["texto"]
        self.assertIn("Vídeo mostra a obra do DNIT.", t)
        self.assertEqual(t.count("Asfalto da BR-010 vira assunto."), 1)
        self.assertNotIn("Siga", t)
        self.assertNotIn("Apuração local sobre", t)
        self.assertIn("Quem procurar (inclusive o contraditório): a definir", t)

    def test_resumo_conta_por_status(self) -> None:
        cont = fila_apuracao.resumo([{"status_apuracao": "Na fila"}, {"status_apuracao": "Na fila"}, {"status_apuracao": "Pendente de Checagem"}])
        self.assertEqual(cont["Na fila"], 2)
        self.assertEqual(sum(cont.values()), 2)


class TestSQLite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "fila.db")
        self.db.start_execution("E", modo="manual")
        for pid in ("P-1", "P-2"):
            self.db.insert_pauta(_pauta(pid), "E")
        self.db.upsert_pendencia("P-1", "q", "d", "i", "e", "a", fila_apuracao.STATUS_AUTOMATICO)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fila_so_lista_o_que_a_redacao_escolheu(self) -> None:
        self.assertEqual(self.db.listar_fila_apuracao(fila_apuracao.STATUS_FILA), [])
        self.db.definir_status_apuracao("P-1", "Na fila", {"proxima_acao": "Ligar"}, {})
        self.db.definir_status_apuracao("P-2", "Em apuração", {}, {"questao_pendente": "Prazo", "proxima_acao": "Pedir"})
        fila = {i["id_pauta"]: i for i in self.db.listar_fila_apuracao(fila_apuracao.STATUS_FILA)}
        self.assertEqual(set(fila), {"P-1", "P-2"})
        self.assertEqual(fila["P-1"]["proxima_acao"], "Ligar")
        self.assertEqual(fila["P-1"]["questao_pendente"], "q")  # o resto da pendência fica
        self.assertEqual(fila["P-2"]["questao_pendente"], "Prazo")  # criada com os padrões da pauta
        self.assertEqual(fila["P-2"]["titulo_jornalistico"], "Obra parada na rua P-2")
        self.db.definir_status_apuracao("P-1", fila_apuracao.STATUS_AUTOMATICO, {}, {})
        self.assertEqual([i["id_pauta"] for i in self.db.listar_fila_apuracao(fila_apuracao.STATUS_FILA)], ["P-2"])
        self.assertEqual(self.db.get_pendencia("P-1")["status_apuracao"], fila_apuracao.STATUS_AUTOMATICO)


class _ClienteFalso:
    def __init__(self, pendencias: List[Dict[str, Any]]) -> None:
        self.pendencias = pendencias
        self.chamadas: List[Tuple[str, str, Any]] = []

    def select(self, table: str, params: Optional[Dict[str, str]] = None, fetch_all: bool = True, **_: Any) -> List[Dict[str, Any]]:
        self.chamadas.append(("select", table, params))
        if table == "pendencias_apuracao":
            return list(self.pendencias)
        return [_pauta("P-1")]

    def upsert(self, table: str, rows: List[Dict[str, Any]], on_conflict: str, **_: Any) -> int:
        self.chamadas.append(("upsert", table, rows))
        return len(rows)

    def patch(self, table: str, filters: Dict[str, str], dados: Dict[str, Any], **_: Any) -> Any:
        self.chamadas.append(("patch", table, (filters, dados)))
        return []


class TestSupabase(unittest.TestCase):
    def _db(self, pend: List[Dict[str, Any]]) -> SupabaseDatabase:
        db = SupabaseDatabase.__new__(SupabaseDatabase)
        db.client = _ClienteFalso(pend)
        return db

    def test_fila_filtra_no_banco(self) -> None:
        db = self._db([{"id_pauta": "P-1", "status_apuracao": "Na fila"}])
        fila = db.listar_fila_apuracao(fila_apuracao.STATUS_FILA)
        self.assertEqual(fila[0]["titulo_jornalistico"], "Obra parada na rua P-1")
        params = db.client.chamadas[0][2]
        self.assertTrue(params["status_apuracao"].startswith('in.("Na fila","Em apuração"'))

    def test_existente_vira_patch_e_nova_vira_upsert(self) -> None:
        db = self._db([{"id_pauta": "P-1", "status_apuracao": "Pendente de Checagem"}])
        db.definir_status_apuracao("P-1", "Na fila", {"proxima_acao": "Ligar"}, {})
        tipo, tabela, (filtro, dados) = db.client.chamadas[-1]
        self.assertEqual((tipo, filtro["id_pauta"], dados["status_apuracao"], dados["proxima_acao"]), ("patch", "eq.P-1", "Na fila", "Ligar"))
        db = self._db([])
        db.definir_status_apuracao("P-9", "Na fila", {}, {"questao_pendente": "Prazo"})
        tipo, _, linhas = db.client.chamadas[-1]
        self.assertEqual((tipo, linhas[0]["id_pauta"], linhas[0]["questao_pendente"]), ("upsert", "P-9", "Prazo"))


class TestRotas(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "rota.db")
        self.db.start_execution("E", modo="manual")
        self.db.insert_pauta(_pauta("P-1"), "E")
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

    def _req(self, metodo: str, caminho: str, payload: Any = None, headers: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, Any]]:
        h = self.h.__new__(self.h)
        h.command, h.path, h.request_version = metodo, caminho, "HTTP/1.1"
        h.requestline = f"{metodo} {caminho} HTTP/1.1"
        h.client_address, h.close_connection, h._headers_buffer = ("203.0.113.9", 0), True, []
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        msg = email.message.Message()
        for k, v in (headers or {}).items():
            msg[k] = v
        msg["Content-Length"] = str(len(body))
        h.headers, h.rfile, h.wfile = msg, io.BytesIO(body), io.BytesIO()
        (h.do_POST if metodo == "POST" else h.do_GET)()
        head, _, resp = h.wfile.getvalue().partition(b"\r\n\r\n")
        if resp[:2] == b"\x1f\x8b":
            import gzip
            resp = gzip.decompress(resp)
        return int(head.decode("latin-1").split(" ", 2)[1]), json.loads(resp.decode("utf-8") or "{}")

    def test_fluxo_completo(self) -> None:
        os.environ[ADMIN_TOKEN_ENV] = "segredo"
        ok = dict(JSON, **{"X-Radar-Token": "segredo"})
        self.assertEqual(self._req("POST", "/api/apuracao/fila", {"id_pauta": "P-1"}, JSON)[0], 401)
        self.assertEqual(self._req("POST", "/api/apuracao/fila", {}, ok)[0], 400)
        self.assertEqual(self._req("POST", "/api/apuracao/fila", {"id_pauta": "P-1", "status": "xx"}, ok)[0], 400)
        self.assertEqual(self._req("POST", "/api/apuracao/fila", {"id_pauta": "NAO"}, ok)[0], 404)

        st, data = self._req("POST", "/api/apuracao/fila", {"id_pauta": "P-1", "documento_necessario": "Contrato"}, ok)
        self.assertEqual((st, data["pendencia"]["status_apuracao"]), (200, "Na fila"))
        self.assertEqual(data["pendencia"]["questao_pendente"], "Prazo de retomada")

        st, data = self._req("GET", "/api/apuracao/fila")
        self.assertEqual((st, data["contagem"]["Na fila"], len(data["itens"])), (200, 1, 1))

        st, data = self._req("GET", "/api/pautas/rascunho?id=P-1")
        self.assertEqual(st, 200)
        self.assertIn("Documento a pedir: Contrato", data["texto"])
        self.assertEqual(self._req("GET", "/api/pautas/rascunho?id=NAO")[0], 404)
        self.assertEqual(self._req("GET", "/api/pautas/rascunho")[0], 400)


class TestPainel(unittest.TestCase):
    def test_painel_tem_fila_rascunho_e_nao_le_pendencias_ao_abrir(self) -> None:
        fonte = painel_completo()
        for trecho in ("btn-modal-fila-pauta", "rascunho-modal", "/api/apuracao/fila", "/api/pautas/rascunho",
                       "Fila de apuração", "copiarRascunho"):
            self.assertIn(trecho, fonte)
        self.assertNotIn("loadPendencias(),", fonte)
        self.assertIn("loadFilaApuracao(),", fonte)


if __name__ == "__main__":
    unittest.main()
