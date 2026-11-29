"""Execuções com status real: FALHOU quando a coleta quebra, PARCIAL com muitas fontes falhando
e recuperação, ao subir o servidor, das execuções que um reinício deixou em EM_ANDAMENTO."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import main
from src import web_server
from src.database import RadarDatabase
from src.supabase_store import SupabaseDatabase, SupabaseRestClient


class TestExecucoesHonestas(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "t.db")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _situacoes(self) -> dict:
        with self.db.connect() as conn:
            return dict(conn.execute("SELECT id_execucao, situacao_execucao FROM execucoes").fetchall())

    def _execucao_iniciada(self, id_execucao: str, horas_atras: float) -> None:
        quando = (datetime.now() - timedelta(hours=horas_atras)).isoformat(timespec="seconds")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO execucoes (id_execucao, data_horario, modo, situacao_execucao) VALUES (?, ?, 'web', 'EM_ANDAMENTO')",
                (id_execucao, quando),
            )

    def test_coleta_que_quebra_termina_como_falhou_e_relanca_o_erro(self) -> None:
        with mock.patch.object(main, "get_database", return_value=self.db), \
                mock.patch.object(main, "has_network", return_value=True), \
                mock.patch.object(main.SearchEngine, "execute_queries", side_effect=RuntimeError("Supabase fora do ar")):
            with self.assertRaises(RuntimeError):
                main.run_radar_cycle(modo="web")
        situacoes = self._situacoes()
        self.assertEqual(list(situacoes.values()), ["FALHOU"])
        with self.db.connect() as conn:
            resumo = json.loads(conn.execute("SELECT resumo_json FROM execucoes").fetchone()[0])
        self.assertIn("Supabase fora do ar", resumo["erro"])

    def test_falha_ao_registrar_a_falha_nao_esconde_o_erro_original(self) -> None:
        with mock.patch.object(main, "get_database", return_value=self.db), \
                mock.patch.object(main, "has_network", return_value=True), \
                mock.patch.object(main.SearchEngine, "execute_queries", side_effect=ValueError("erro original")), \
                mock.patch.object(self.db, "finish_execution", side_effect=OSError("disco cheio")):
            with self.assertRaisesRegex(ValueError, "erro original"):
                main.run_radar_cycle(modo="web")

    def test_situacao_parcial_com_mais_da_metade_das_fontes_falhando(self) -> None:
        self.assertEqual(main.situacao_da_execucao(22, 21), "PARCIAL")
        self.assertEqual(main.situacao_da_execucao(22, 12), "PARCIAL")
        self.assertEqual(main.situacao_da_execucao(22, 11), "CONCLUIDA")
        self.assertEqual(main.situacao_da_execucao(22, 4), "CONCLUIDA")
        self.assertEqual(main.situacao_da_execucao(0, 0), "CONCLUIDA")

    def test_ciclo_sem_itens_registra_e_devolve_a_situacao(self) -> None:
        base = Path(self.tmp.name)
        (base / "fontes.csv").write_text("nome,tipo,url,prioridade,temas\n", encoding="utf-8")
        vazio = {"itens_coletados": [], "relatorio_consultas": []}
        with mock.patch.object(main, "get_database", return_value=self.db), \
                mock.patch.object(main, "has_network", return_value=True), \
                mock.patch.object(main, "FONTES_CSV_PATH", base / "fontes.csv"), \
                mock.patch.object(main, "OUTPUT_DIR", base / "out"), \
                mock.patch.object(main.SearchEngine, "execute_queries", return_value=vazio):
            res = main.run_radar_cycle(modo="web")
        self.assertEqual(res["situacao_execucao"], "CONCLUIDA")
        self.assertEqual(list(self._situacoes().values()), ["CONCLUIDA"])

    def test_recupera_so_execucoes_antigas(self) -> None:
        self._execucao_iniciada("EXEC-ANTIGA", horas_atras=8)
        self._execucao_iniciada("EXEC-RODANDO", horas_atras=0.1)
        self.assertEqual(self.db.recover_interrupted_executions(), 1)
        situacoes = self._situacoes()
        self.assertEqual(situacoes["EXEC-ANTIGA"], "INTERROMPIDA_RECUPERADA")
        self.assertEqual(situacoes["EXEC-RODANDO"], "EM_ANDAMENTO")
        self.assertEqual(self.db.recover_interrupted_executions(idade_minima_s=0), 1)

    def test_servidor_recupera_ao_subir_e_nao_cai_se_o_banco_falhar(self) -> None:
        self._execucao_iniciada("EXEC-PRESA", horas_atras=24)
        self.assertEqual(web_server.recuperar_execucoes_presas(lambda: self.db), 1)
        self.assertEqual(self._situacoes()["EXEC-PRESA"], "INTERROMPIDA_RECUPERADA")

        def banco_fora() -> RadarDatabase:
            raise RuntimeError("Supabase indisponível")

        self.assertEqual(web_server.recuperar_execucoes_presas(banco_fora), 0)

    def test_supabase_filtra_por_situacao_e_idade(self) -> None:
        chamadas = []

        def transport(method, url, headers, body, timeout):
            chamadas.append((method, urllib.parse.unquote(url)))
            if method == "GET":
                return 200, {}, b'[{"id_execucao": "EXEC-1"}]'
            return 204, {}, b""

        supa = SupabaseDatabase(SupabaseRestClient("https://projeto.supabase.co", "chave-secreta", transport=transport))
        self.assertEqual(supa.recover_interrupted_executions(), 1)
        metodo_get, url_get = chamadas[0]
        metodo_patch, url_patch = chamadas[-1]
        self.assertEqual((metodo_get, metodo_patch), ("GET", "PATCH"))
        for url in (url_get, url_patch):
            self.assertIn("situacao_execucao=eq.EM_ANDAMENTO", url)
            self.assertIn("data_horario=lt.", url)


if __name__ == "__main__":
    unittest.main()
