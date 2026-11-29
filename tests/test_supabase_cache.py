"""Leituras enxutas do Supabase: tabelas pequenas guardadas por pouco tempo, descartadas a cada
gravação, e /api/stats sem baixar a tabela de execuções. Hermético: transporte falso, sem rede."""
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from typing import Dict, List, Tuple

from src.database import RadarDatabase
from src.supabase_store import CacheTabelas, SupabaseDatabase, SupabaseRestClient


class Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class BancoFalso:
    """PostgREST mínimo: GET devolve as linhas da tabela; POST/PATCH/DELETE só contam."""

    def __init__(self) -> None:
        self.tabelas: Dict[str, List[dict]] = {
            "pncp_contratos": [{"numero_controle_pncp": "C1", "ano_contrato": 2026, "valor_global": 10.0}],
            "pncp_retificacoes": [],
            "pncp_ignorados": [],
            "pautas": [{"id_pauta": "P1", "titulo_jornalistico": "A"}],
            "pautas_arquivadas": [],
        }
        self.chamadas: List[Tuple[str, str]] = []

    def __call__(self, method, url, headers, body, timeout):
        caminho = urllib.parse.urlparse(url).path.rsplit("/", 1)[-1]
        self.chamadas.append((method, caminho))
        if method == "GET":
            if headers.get("Prefer") == "count=exact":
                n = len(self.tabelas.get(caminho, []))
                return 200, {"Content-Range": f"0-0/{n}"}, b"[]"
            return 200, {}, json.dumps(self.tabelas.get(caminho, [])).encode()
        if method == "POST" and body:
            self.tabelas.setdefault(caminho, []).extend(json.loads(body))
        return 201, {}, b""

    def gets(self, tabela: str) -> int:
        return sum(1 for m, c in self.chamadas if m == "GET" and c == tabela)


class TestCacheTabelas(unittest.TestCase):
    def setUp(self) -> None:
        self.relogio = Relogio()
        self.banco = BancoFalso()
        cache = CacheTabelas(ttl=60, relogio=self.relogio)
        self.db = SupabaseDatabase(
            SupabaseRestClient("https://projeto.supabase.co", "chave", transport=self.banco, cache=cache)
        )

    def test_leituras_repetidas_vao_uma_vez_ao_banco(self) -> None:
        for _ in range(5):
            self.db.get_pncp_resumo()
            self.db.get_all_pautas()
        self.assertEqual(self.banco.gets("pncp_contratos"), 1)
        self.assertEqual(self.banco.gets("pautas"), 1)

    def test_prazo_vencido_le_de_novo(self) -> None:
        self.db.get_all_pautas()
        self.relogio.t += 61
        self.db.get_all_pautas()
        self.assertEqual(self.banco.gets("pautas"), 2)

    def test_gravacao_descarta_so_a_tabela_gravada(self) -> None:
        self.db.get_all_pautas()
        self.db.get_pncp_resumo()
        self.db.client.insert("pautas", [{"id_pauta": "P2", "titulo_jornalistico": "B"}])
        ids = [p["id_pauta"] for p in self.db.get_all_pautas()]
        self.assertIn("P2", ids)
        self.db.get_pncp_resumo()
        self.assertEqual(self.banco.gets("pautas"), 2)
        self.assertEqual(self.banco.gets("pncp_contratos"), 1)

    def test_quem_altera_a_lista_nao_suja_o_cache(self) -> None:
        self.db.client.select("pautas")[0]["titulo_jornalistico"] = "mexido"
        self.assertEqual(self.db.client.select("pautas")[0]["titulo_jornalistico"], "A")

    def test_tabela_fora_da_lista_nao_e_guardada(self) -> None:
        self.db.client.select("execucoes")
        self.db.client.select("execucoes")
        self.assertEqual(self.banco.gets("execucoes"), 2)

    def test_gravacao_durante_leitura_nao_guarda_o_velho(self) -> None:
        cache = CacheTabelas(ttl=60, relogio=self.relogio)

        def ler():
            cache.invalidar("b", "pautas")
            return [{"id": 1}]

        cache.obter("b", "pautas", None, ler)
        chamadas = []
        cache.obter("b", "pautas", None, lambda: chamadas.append(1) or [])
        self.assertEqual(chamadas, [1])

    def test_sem_cache_quando_transporte_falso_sem_cache(self) -> None:
        banco = BancoFalso()
        db = SupabaseDatabase(SupabaseRestClient("https://projeto.supabase.co", "chave", transport=banco))
        db.get_all_pautas()
        db.get_all_pautas()
        self.assertEqual(banco.gets("pautas"), 2)


class TestResumoExecucoes(unittest.TestCase):
    def test_supabase_conta_e_pega_so_a_ultima(self) -> None:
        urls = []

        def transport(method, url, headers, body, timeout):
            urls.append(urllib.parse.unquote(url))
            if headers.get("Prefer") == "count=exact":
                return 200, {"Content-Range": "0-0/42"}, b"[]"
            return 200, {}, b'[{"data_horario": "2026-11-29T21:30:00"}]'

        db = SupabaseDatabase(SupabaseRestClient("https://projeto.supabase.co", "chave", transport=transport))
        self.assertEqual(db.resumo_execucoes(), (42, "2026-11-29T21:30:00"))
        self.assertIn("limit=1", urls[1])
        self.assertIn("order=data_horario.desc", urls[1])

    def test_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = RadarDatabase(Path(tmp) / "t.db")
            self.assertEqual(db.resumo_execucoes(), (0, ""))
            db.start_execution("EXEC-1", modo="web")
            db.start_execution("EXEC-2", modo="web")
            total, ultima = db.resumo_execucoes()
            self.assertEqual(total, 2)
            self.assertTrue(ultima)


if __name__ == "__main__":
    unittest.main()
