"""Correções da varredura de 2026-12-01: fontes do painel na coleta, ordem das consultas,
nova tentativa após 429, contagem honesta de fontes com falha e 'Broken pipe' sem traceback."""
from __future__ import annotations

import email.message
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, List
from unittest import mock

import main
from src.config import CONSULTAS_CASCATA, CONSULTAS_DERIVADAS, CONSULTAS_OBRIGATORIAS
from src.database import RadarDatabase
from src.live_news import LiveNewsFetcher
from src.query_runner import STATUS_COM_ITENS, STATUS_LIMITE, QueryRunner
from src.search_engine import SearchEngine
from src.source_manager import ORIGEM_PAINEL, SourceManager
from src.supabase_store import SupabaseDatabase
from src.web_server import RadarAPIHandler

CSV = (
    "nome,tipo,url,prioridade,temas\n"
    "Portal da Prefeitura,Portal Oficial,https://imperatriz.ma.gov.br/,Alta,obras\n"
)


def consulta_da_url(url: str) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0]
    return q.rsplit(" when:", 1)[0]


def rss(consulta: str) -> str:
    return (
        "<rss><channel><item><title>Imperatriz: " + consulta + "</title>"
        "<link>https://exemplo.com.br/" + urllib.parse.quote(consulta) + "</link>"
        "<pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>"
    )


def parse(xml: str, consulta: str) -> List[dict]:
    return LiveNewsFetcher.parse_rss_xml(xml, default_source_name="X", consulta_origem=consulta)


def erro_429(url: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, 429, "Too Many Requests", email.message.Message(), None)


class Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class TestFontesDoPainel(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.db = RadarDatabase(base / "t.db")
        self.csv = base / "fontes.csv"
        self.csv.write_text(CSV, encoding="utf-8")
        self.sm = SourceManager(self.db, self.csv)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fonte_do_painel_sobrevive_ao_csv_apagado_no_deploy(self) -> None:
        self.sm.register_new_source("Perfil X", "Instagram", "https://www.instagram.com/perfilx/")
        self.csv.write_text(CSV, encoding="utf-8")  # deploy: o CSV volta ao do repositório
        urls = [f["url"] for f in self.sm.load_sources()]
        self.assertEqual(urls, ["https://imperatriz.ma.gov.br/", "https://www.instagram.com/perfilx/"])

    def test_linha_antiga_fora_do_csv_nao_volta_para_a_coleta(self) -> None:
        self.db.upsert_fonte({"nome": "G1 antigo", "tipo": "Veículo", "url": "https://g1.globo.com/velho/",
                              "prioridade": "Alta", "temas": "", "erro_identificado": "HTTP Error 404"})
        urls = [f["url"] for f in self.sm.load_sources()]
        self.assertEqual(urls, ["https://imperatriz.ma.gov.br/"])

    def test_recarregar_csv_nao_rebaixa_origem_do_painel(self) -> None:
        url = "https://imperatriz.ma.gov.br/"
        self.sm.register_new_source("Portal da Prefeitura", "Portal Oficial", url, persist_csv=False)
        self.sm.load_sources_from_csv()
        self.assertEqual(self.db.get_fonte_by_url(url)["origem"], ORIGEM_PAINEL)
        self.assertEqual(len(self.sm.load_sources()), 1)

    def test_fonte_csv_nova_tem_origem_csv(self) -> None:
        self.sm.load_sources_from_csv()
        self.assertEqual(self.db.get_fonte_by_url("https://imperatriz.ma.gov.br/")["origem"], "csv")

    def test_supabase_grava_origem_painel_e_nao_rebaixa(self) -> None:
        store = SupabaseDatabase.__new__(SupabaseDatabase)
        store.client = mock.Mock()
        store.get_fonte_by_url = mock.Mock(return_value={"url": "https://a.com.br/", "origem": "painel"})
        store.upsert_fonte({"url": "https://a.com.br/", "nome": "A", "origem": ""})
        self.assertNotIn("origem", store.client.upsert.call_args[0][1][0])
        store.upsert_fonte({"url": "https://a.com.br/", "nome": "A", "origem": "painel"})
        self.assertEqual(store.client.upsert.call_args[0][1][0]["origem"], "painel")


class TestContagemDeFalhas(unittest.TestCase):
    def test_so_conta_fontes_do_ciclo(self) -> None:
        ciclo = [{"url": "https://ifma.edu.br/"}, {"url": "https://ok.com.br/"}]
        banco = [
            {"url": "https://ifma.edu.br/", "situacao_funcionamento": "Acesso limitado / Bloqueio"},
            {"url": "https://ok.com.br/", "situacao_funcionamento": "Ativa e acessível", "erro_identificado": ""},
            {"url": "https://g1.globo.com/velho/", "situacao_funcionamento": "Acesso limitado / Bloqueio",
             "erro_identificado": "HTTP Error 404"},
        ]
        self.assertEqual(main.contar_fontes_com_falha(ciclo, banco), 1)


class TestOrdemDasConsultas(unittest.TestCase):
    def test_derivadas_e_painel_antes_da_cascata(self) -> None:
        fontes = mock.Mock()
        fontes.load_sources.return_value = []
        engine = SearchEngine(db=mock.Mock(), source_manager=fontes, page_collector=mock.Mock(),
                              error_monitor=mock.Mock())
        vistas: List[str] = []

        def fake_get(self_: Any, url: str, max_bytes: int = 0, timeout: Any = None) -> str:
            if "news.google.com" in url:
                vistas.append(consulta_da_url(url))
                return rss(consulta_da_url(url))
            raise OSError("fora do teste")

        with mock.patch.object(LiveNewsFetcher, "_http_get_text", fake_get), \
                mock.patch.dict("os.environ", {"RADAR_QUERY_DELAY_SECONDS": "0", "RADAR_QUERY_BUDGET_SECONDS": "600"}):
            engine.execute_queries("EXEC-T", consultas_adicionais=["enchente"])

        n = len(CONSULTAS_OBRIGATORIAS) + len(CONSULTAS_DERIVADAS)
        self.assertEqual(vistas[len(CONSULTAS_OBRIGATORIAS):n], list(CONSULTAS_DERIVADAS))
        self.assertEqual(vistas[n], "enchente Imperatriz")
        self.assertEqual(vistas[n + 1:], list(CONSULTAS_CASCATA))

    def test_orcamento_padrao_cabe_as_50_consultas(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            runner = QueryRunner(lambda u: "", parse)
        # ~1,1 s por consulta no Render (requisição + pausa de 0,5 s)
        total = len(CONSULTAS_OBRIGATORIAS) + len(CONSULTAS_DERIVADAS) + len(CONSULTAS_CASCATA)
        self.assertGreaterEqual(runner.budget_seconds, total * 1.1 + runner.pausa_limite_seconds)


class TestNovaTentativaNoLimite(unittest.TestCase):
    def _rodar(self, falhas: dict, n: int = 4, pausa: float = 20, orcamento: float = 90):
        relogio = Relogio()
        chamadas: List[str] = []

        def http_get(url: str) -> str:
            c = consulta_da_url(url)
            chamadas.append(c)
            if falhas.get(c, 0) > 0:
                falhas[c] -= 1
                raise erro_429(url)
            return rss(c)

        res = QueryRunner(http_get, parse, delay_seconds=0, budget_seconds=orcamento,
                          pausa_limite_seconds=pausa, clock=relogio, sleep=relogio.sleep
                          ).run([f"Q{i}" for i in range(1, n + 1)])
        return res, chamadas, relogio

    def test_429_passageiro_espera_e_continua(self) -> None:
        res, chamadas, relogio = self._rodar({"Q2": 1})
        self.assertEqual(chamadas, ["Q1", "Q2", "Q2", "Q3", "Q4"])
        self.assertEqual({r["status"] for r in res["relatorio"]}, {STATUS_COM_ITENS})
        self.assertEqual(res["pausas_por_limite"], 1)
        self.assertEqual(relogio.t, 20)

    def test_429_persistente_para_as_restantes(self) -> None:
        res, chamadas, _ = self._rodar({"Q2": 2})
        self.assertEqual(chamadas, ["Q1", "Q2", "Q2"])
        self.assertEqual([r["status"] for r in res["relatorio"]],
                         [STATUS_COM_ITENS, STATUS_LIMITE, STATUS_LIMITE, STATUS_LIMITE])

    def test_no_maximo_duas_pausas_por_rodada(self) -> None:
        res, chamadas, _ = self._rodar({"Q1": 1, "Q2": 1, "Q3": 1}, orcamento=600)
        self.assertEqual(chamadas, ["Q1", "Q1", "Q2", "Q2", "Q3"])
        self.assertEqual(res["relatorio"][2]["status"], STATUS_LIMITE)

    def test_sem_tempo_no_orcamento_nao_pausa(self) -> None:
        res, chamadas, relogio = self._rodar({"Q1": 1}, orcamento=15)
        self.assertEqual(chamadas, ["Q1"])
        self.assertEqual(relogio.t, 0)


class TestBrokenPipe(unittest.TestCase):
    def test_cliente_que_desconecta_nao_gera_traceback(self) -> None:
        h = RadarAPIHandler.__new__(RadarAPIHandler)
        with mock.patch("http.server.BaseHTTPRequestHandler.handle", side_effect=BrokenPipeError(32, "Broken pipe")):
            h.handle()  # não levanta
        self.assertTrue(h.close_connection)

    def test_outros_erros_continuam_aparecendo(self) -> None:
        h = RadarAPIHandler.__new__(RadarAPIHandler)
        with mock.patch("http.server.BaseHTTPRequestHandler.handle", side_effect=ValueError("bug")):
            with self.assertRaises(ValueError):
                h.handle()


if __name__ == "__main__":
    unittest.main()
