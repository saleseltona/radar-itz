"""Menos tráfego de saída do Supabase: pedidos simultâneos iguais compartilham uma leitura,
/api/stats conta as pendências no banco e as respostas vêm compactadas (gzip).

Hermético: transportes falsos e um servidor HTTP local; sem rede externa.
"""
from __future__ import annotations

import gzip
import http.server
import json
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

from src.database import RadarDatabase
from src.rotas.pautas import RotasPautas
from src.supabase_store import (
    CacheTabelas,
    SupabaseDatabase,
    SupabaseRestClient,
    _default_urllib_transport,
    descompactar_resposta,
)


class BancoLento:
    """PostgREST mínimo. GET de `pautas` demora um pouco, para os pedidos chegarem juntos."""

    def __init__(self, atraso: float = 0.15) -> None:
        self.atraso = atraso
        self.linhas = [{"id_pauta": f"P{i}", "titulo_jornalistico": f"T{i}"} for i in range(5)]
        self.gets = 0
        self.falhar_proximos = 0
        self.ao_ler = None  # chamado dentro do GET (simula gravação concorrente)
        self.cabecalhos: List[Dict[str, str]] = []
        self._lock = threading.Lock()

    def __call__(self, method, url, headers, body, timeout):
        tabela = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
        self.cabecalhos.append(dict(headers))
        if method != "GET":
            return 204, {}, b""
        with self._lock:
            self.gets += 1
            falhar = self.falhar_proximos > 0
            if falhar:
                self.falhar_proximos -= 1
        time.sleep(self.atraso)
        if falhar:
            raise OSError("conexão caiu")
        if self.ao_ler is not None:
            gancho, self.ao_ler = self.ao_ler, None
            gancho()
        if headers.get("Prefer") == "count=exact":
            return 200, {"Content-Range": "0-0/1085"}, b"[]"
        return 200, {}, json.dumps(self.linhas if tabela == "pautas" else []).encode()


def _em_paralelo(n: int, alvo) -> List[Any]:
    resultados: List[Any] = [None] * n
    barreira = threading.Barrier(n)

    def rodar(i: int) -> None:
        barreira.wait()
        try:
            resultados[i] = alvo()
        except Exception as exc:  # noqa: BLE001
            resultados[i] = exc

    threads = [threading.Thread(target=rodar, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    return resultados


class TestLeituraCompartilhada(unittest.TestCase):
    def setUp(self) -> None:
        self.banco = BancoLento()
        self.cliente = SupabaseRestClient(
            "https://projeto.supabase.co", "chave", transport=self.banco,
            cache=CacheTabelas(ttl=60, espera_compartilhada=5),
        )

    def test_tres_pedidos_juntos_fazem_uma_leitura(self) -> None:
        # Painel abre /api/pautas, /api/pautas/cascata e /api/stats ao mesmo tempo.
        res = _em_paralelo(3, lambda: self.cliente.select("pautas"))
        self.assertEqual(self.banco.gets, 1)
        for r in res:
            self.assertEqual([p["id_pauta"] for p in r], [f"P{i}" for i in range(5)])

    def test_quem_recebe_pode_alterar_sem_afetar_os_outros(self) -> None:
        a, b = _em_paralelo(2, lambda: self.cliente.select("pautas"))
        a[0]["titulo_jornalistico"] = "mexido"
        self.assertEqual(b[0]["titulo_jornalistico"], "T0")
        self.assertEqual(self.cliente.select("pautas")[0]["titulo_jornalistico"], "T0")

    def test_gravacao_no_meio_nao_vira_erro_e_nao_guarda_o_velho(self) -> None:
        # Uma gravação cruza a leitura compartilhada: ninguém recebe erro; quem esperava lê de novo.
        self.banco.ao_ler = lambda: self.cliente.insert("pautas", [{"id_pauta": "P9"}])
        res = _em_paralelo(3, lambda: self.cliente.select("pautas"))
        for r in res:
            self.assertIsInstance(r, list, f"pedido falhou: {r!r}")
        antes = self.banco.gets
        self.cliente.select("pautas")
        self.assertEqual(self.banco.gets, antes, "a leitura depois da gravação devia ter ficado guardada")

    def test_falha_do_primeiro_nao_derruba_os_outros(self) -> None:
        self.banco.falhar_proximos = 1
        res = _em_paralelo(3, lambda: self.cliente.select("pautas"))
        falhas = [r for r in res if isinstance(r, Exception)]
        self.assertEqual(len(falhas), 1, "só o pedido que estava lendo deve ver a falha")
        self.assertEqual(sum(isinstance(r, list) for r in res), 2)

    def test_leitura_travada_nao_prende_os_outros_alem_do_prazo(self) -> None:
        self.cliente.cache = CacheTabelas(ttl=60, espera_compartilhada=0.2)
        self.banco.atraso = 0.0
        travar = threading.Event()
        original = self.banco.__call__

        def transporte(method, url, headers, body, timeout):
            if not travar.is_set():
                travar.set()
                time.sleep(1.0)  # primeiro pedido trava
            return original(method, url, headers, body, timeout)

        self.cliente.transport = transporte
        lider = threading.Thread(target=lambda: self.cliente.select("pautas"))
        lider.start()
        travar.wait(1)
        inicio = time.monotonic()
        r = self.cliente.select("pautas")
        self.assertLess(time.monotonic() - inicio, 0.8)
        self.assertEqual(len(r), 5)
        lider.join(3)

    def test_tabelas_e_filtros_diferentes_nao_se_misturam(self) -> None:
        _em_paralelo(2, lambda: self.cliente.select("pautas"))
        self.cliente.select("pautas", params={"order": "id_pauta.asc"})
        self.assertEqual(self.banco.gets, 2)


class TestStatsContaPendencias(unittest.TestCase):
    def test_supabase_conta_no_banco(self) -> None:
        banco = BancoLento(atraso=0)
        db = SupabaseDatabase(SupabaseRestClient("https://projeto.supabase.co", "chave", transport=banco))
        self.assertEqual(db.contar_pendencias(), 1085)
        self.assertEqual(banco.cabecalhos[-1].get("Range"), "0-0")

    def test_sqlite_conta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = RadarDatabase(Path(tmp) / "t.db")
            self.assertEqual(db.contar_pendencias(), 0)
            db.upsert_pendencia(
                id_pauta="P1", questao_pendente="q", documento_necessario="d", instituicao_ou_pessoa="i",
                evidencia_disponivel="e", proxima_acao="a", status_apuracao="Pendente de Checagem",
            )
            self.assertEqual(db.contar_pendencias(), 1)

    def test_rota_stats_nao_baixa_as_pendencias(self) -> None:
        db = mock.Mock()
        db.get_all_pautas.return_value = []
        db.get_all_pautas_arquivadas.return_value = []
        db.resumo_execucoes.return_value = (0, "")
        db.get_all_fontes.return_value = []
        db.contar_pendencias.return_value = 7
        db.get_pncp_resumo.return_value = {}
        rota = RotasPautas()
        rota.send_json_response = mock.Mock()
        rota._get_stats(db, {}, "/api/stats")
        db.get_all_pendencias.assert_not_called()
        self.assertEqual(rota.send_json_response.call_args[0][0]["total_pendencias"], 7)


class _Gzip(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        corpo = json.dumps([{"id_pauta": "P1", "texto": "x" * 2000}]).encode()
        pediu = "gzip" in (self.headers.get("Accept-Encoding") or "")
        if pediu:
            corpo = gzip.compress(corpo)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if pediu:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *args) -> None:
        pass


class TestGzip(unittest.TestCase):
    def test_cliente_pede_gzip(self) -> None:
        banco = BancoLento(atraso=0)
        SupabaseRestClient("https://projeto.supabase.co", "chave", transport=banco).select("pautas", fetch_all=False)
        self.assertEqual(banco.cabecalhos[-1].get("Accept-Encoding"), "gzip")

    def test_transporte_real_descompacta(self) -> None:
        srv = http.server.HTTPServer(("127.0.0.1", 0), _Gzip)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{srv.server_port}/rest/v1/pautas"
            status, cab, dados = _default_urllib_transport("GET", url, {"Accept-Encoding": "gzip"}, None, 5)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(dados)[0]["id_pauta"], "P1")
            self.assertNotIn("content-encoding", cab)
        finally:
            srv.shutdown()

    def test_sem_gzip_passa_igual(self) -> None:
        self.assertEqual(descompactar_resposta({}, b"[]"), b"[]")
        self.assertEqual(descompactar_resposta({"content-encoding": "gzip"}, gzip.compress(b"[1]")), b"[1]")


if __name__ == "__main__":
    unittest.main()
