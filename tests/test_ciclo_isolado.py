"""Varredura em processo filho de baixa prioridade: resultado, falhas e limpeza do cache.

Os alvos falsos rodam num filho real (fork), sem rede nem banco.
"""
from __future__ import annotations

import multiprocessing
import os
import sys
import unittest
from unittest import mock

from src import ciclo_isolado
from src.ciclo_isolado import FalhaVarreduraIsolada, executar_em_processo
from src.supabase_store import CacheTabelas


def _alvo_ok(conexao, modo, consultas):
    ciclo_isolado._baixar_prioridade()
    conexao.send(("ok", {"modo": modo, "consultas": consultas, "nice": os.nice(0)}))
    conexao.close()


def _alvo_erro(conexao, modo, consultas):
    conexao.send(("erro", "ValueError: deu ruim"))
    conexao.close()


def _alvo_morre(conexao, modo, consultas):
    os._exit(3)


def _alvo_mudo(conexao, modo, consultas):
    import time

    time.sleep(30)


@unittest.skipIf(sys.platform.startswith("win"), "fork indisponível no Windows")
class TestCicloIsolado(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = multiprocessing.get_context("fork")
        self.limpezas = 0

    def _limpar(self) -> None:
        self.limpezas += 1

    def test_devolve_resultado_do_filho_com_prioridade_baixa(self) -> None:
        res = executar_em_processo(
            modo="web", consultas=["a"], alvo=_alvo_ok, contexto=self.ctx, ao_terminar=self._limpar
        )
        self.assertEqual(res["modo"], "web")
        self.assertEqual(res["consultas"], ["a"])
        self.assertGreater(res["nice"], os.nice(0))
        self.assertEqual(self.limpezas, 1)

    def test_erro_do_filho_vira_excecao_e_limpa_cache(self) -> None:
        with self.assertRaisesRegex(FalhaVarreduraIsolada, "deu ruim"):
            executar_em_processo(alvo=_alvo_erro, contexto=self.ctx, ao_terminar=self._limpar)
        self.assertEqual(self.limpezas, 1)

    def test_filho_que_morre_sem_responder(self) -> None:
        with self.assertRaisesRegex(FalhaVarreduraIsolada, "código 3"):
            executar_em_processo(alvo=_alvo_morre, contexto=self.ctx, ao_terminar=self._limpar)
        self.assertEqual(self.limpezas, 1)

    def test_prazo_estourado_encerra_o_filho(self) -> None:
        with self.assertRaisesRegex(FalhaVarreduraIsolada, "interrompida"):
            executar_em_processo(alvo=_alvo_mudo, contexto=self.ctx, prazo_segundos=0.5)

    def test_resultado_vira_tipos_simples(self) -> None:
        from datetime import datetime

        self.assertEqual(ciclo_isolado._para_json({"d": datetime(2026, 12, 1)}), {"d": "2026-12-01 00:00:00"})


class TestInterruptor(unittest.TestCase):
    def test_variavel_desliga_o_processo_separado(self) -> None:
        with mock.patch.dict(os.environ, {"RADAR_VARREDURA_PROCESSO": "0"}):
            self.assertFalse(ciclo_isolado.processo_separado_habilitado())
        with mock.patch.dict(os.environ, {"RADAR_VARREDURA_PROCESSO": ""}):
            self.assertTrue(ciclo_isolado.processo_separado_habilitado())

    def test_modo_antigo_roda_na_mesma_thread(self) -> None:
        from src import web_server

        with mock.patch.dict(os.environ, {"RADAR_VARREDURA_PROCESSO": "0"}), mock.patch.object(
            web_server, "run_radar_cycle", lambda **kw: {"pautas_novas": 1, "kw": kw}
        ), mock.patch.object(web_server, "executar_em_processo") as em_processo:
            res = web_server.executar_varredura(["x"])
        em_processo.assert_not_called()
        self.assertEqual(res["kw"], {"modo": "web", "consultas_adicionais": ["x"]})

    def test_modo_novo_usa_processo_e_limpa_cache(self) -> None:
        from src import web_server

        with mock.patch.dict(os.environ, {"RADAR_VARREDURA_PROCESSO": "1"}), mock.patch.object(
            web_server, "executar_em_processo", return_value={"pautas_novas": 4}
        ) as em_processo:
            res = web_server.executar_varredura(None)
        self.assertEqual(res, {"pautas_novas": 4})
        self.assertIs(em_processo.call_args.kwargs["ao_terminar"], web_server._limpar_caches_apos_varredura)

    def test_falha_no_filho_fecha_execucao_presa(self) -> None:
        from src import web_server

        with mock.patch.dict(os.environ, {"RADAR_VARREDURA_PROCESSO": "1"}), mock.patch.object(
            web_server, "executar_em_processo", side_effect=FalhaVarreduraIsolada("morreu")
        ), mock.patch.object(web_server, "recuperar_execucoes_presas") as recuperar:
            with self.assertRaises(FalhaVarreduraIsolada):
                web_server.executar_varredura(None)
        recuperar.assert_called_once()


class TestLimparCache(unittest.TestCase):
    def test_limpar_descarta_tudo_e_barra_leitura_em_curso(self) -> None:
        cache = CacheTabelas(ttl=60, relogio=lambda: 0.0)
        cache.obter("b", "pautas", None, lambda: [{"id": 1}])
        lidas = []

        def ler_e_limpar_no_meio():
            cache.limpar()  # outro processo gravou enquanto esta leitura acontecia
            lidas.append(1)
            return [{"id": 2}]

        cache.limpar()
        self.assertEqual(cache.obter("b", "pautas", None, ler_e_limpar_no_meio), [{"id": 2}])
        # a leitura que cruzou a limpeza não foi guardada: a próxima lê de novo
        self.assertEqual(cache.obter("b", "pautas", None, lambda: [{"id": 3}]), [{"id": 3}])


if __name__ == "__main__":
    unittest.main()
