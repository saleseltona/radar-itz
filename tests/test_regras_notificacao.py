"""Regras das notificações: só urgente na hora, resumo às 7h, silêncio 22h–6h. Herméticos."""
from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from typing import Any, Dict, List
from unittest import mock

from src import regras_notificacao as rn
from src import web_push

LOCAL = rn.FUSO_LOCAL


def _momento(h: int) -> datetime:
    return datetime(2026, 12, 15, h, 30, tzinfo=LOCAL)


class _Env(unittest.TestCase):
    VARS = ("RADAR_PUSH_REGRAS", "RADAR_PUSH_SILENCIO", "RADAR_PUSH_RESUMO_HORA", "RADAR_PUSH_CRITICO_NO_SILENCIO")

    def setUp(self) -> None:
        self._salvo = {k: os.environ.pop(k, None) for k in self.VARS}
        self.tmp = tempfile.TemporaryDirectory()
        self.arquivo = os.path.join(self.tmp.name, "estado.json")
        self._arq = mock.patch.object(rn, "ARQUIVO_ESTADO", self.arquivo)
        self._arq.start()

    def tearDown(self) -> None:
        self._arq.stop()
        for k, v in self._salvo.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()


class TestRegras(_Env):
    def test_silencio_atravessa_meia_noite(self) -> None:
        self.assertTrue(rn.em_silencio(_momento(23)))
        self.assertTrue(rn.em_silencio(_momento(3)))
        self.assertFalse(rn.em_silencio(_momento(6)))
        self.assertFalse(rn.em_silencio(_momento(21)))
        os.environ["RADAR_PUSH_SILENCIO"] = ""
        self.assertFalse(rn.em_silencio(_momento(23)))

    def test_rodada_sem_critica_nao_avisa(self) -> None:
        res = {"pautas_novas": 5, "pautas_novas_ids": ["A"], "pautas_novas_criticas": []}
        self.assertIsNone(rn.filtrar_resultado("varredura", res, _momento(14)))

    def test_so_criticas_e_furam_silencio(self) -> None:
        res = {"pautas_novas": 5, "pautas_novas_ids": ["A", "B"], "pautas_novas_titulos": ["x"],
               "pautas_novas_criticas": [{"id": "B", "titulo": "Incêndio no Mercadinho"}]}
        out = rn.filtrar_resultado("varredura", res, _momento(23))
        self.assertEqual(out["pautas_novas_ids"], ["B"])
        self.assertEqual(out["pautas_novas"], 1)
        payload = web_push.montar_notificacao("varredura", out)
        self.assertEqual(payload["title"], "Pauta urgente no Radar")
        self.assertIn("novas=B", payload["url"])
        os.environ["RADAR_PUSH_CRITICO_NO_SILENCIO"] = "0"
        self.assertIsNone(rn.filtrar_resultado("varredura", res, _momento(23)))
        self.assertIsNotNone(rn.filtrar_resultado("varredura", res, _momento(14)))

    def test_pncp_vai_para_o_resumo(self) -> None:
        self.assertIsNone(rn.filtrar_resultado("pncp", {"inseridos": 3, "modo": "incremental"}, _momento(14)))
        self.assertIsNone(rn.filtrar_resultado("pncp", {"inseridos": 9, "modo": "carga"}, _momento(14)))
        self.assertEqual(rn._ler_estado(self.arquivo)["pncp_pendentes"], 3)

    def test_desligado_volta_ao_antigo(self) -> None:
        os.environ["RADAR_PUSH_REGRAS"] = "0"
        res = {"pautas_novas": 2, "pautas_novas_criticas": []}
        self.assertIs(rn.filtrar_resultado("varredura", res, _momento(23)), res)
        self.assertIn("cada rodada", rn.descricao()["texto"])

    def test_critica_pela_emergencia_ou_triagem(self) -> None:
        with mock.patch("src.triagem.classificar", return_value={"urgencia": "hoje"}):
            self.assertTrue(rn.e_critica({"emergencia_sinalizada": 1}))
            self.assertFalse(rn.e_critica({"emergencia_sinalizada": 0}))
        with mock.patch("src.triagem.classificar", return_value={"urgencia": "sem_prazo"}):
            self.assertFalse(rn.e_critica({"emergencia_sinalizada": 1}))
        with mock.patch("src.triagem.classificar", return_value={"urgencia": "critica"}):
            self.assertEqual(rn.criticas([{"id_pauta": "P", "titulo_jornalistico": "T"}]), [{"id": "P", "titulo": "T"}])
        with mock.patch("src.triagem.classificar", return_value={"urgencia": "hoje"}):
            self.assertEqual(rn.criticas([{"id_pauta": "P"}]), [])


class TestTriagemReal(unittest.TestCase):
    def test_escola_de_samba_nao_e_a_cidade(self) -> None:
        p = {"id_pauta": "X", "titulo_jornalistico": "Bicheiro morto no Rio era filho de presidente da escola de samba Imperatriz",
             "data_publicacao": "2026-12-08", "nivel_geografico": "N1", "fonte_principal": "G1", "nivel_verificacao": "Confirmado"}
        from datetime import date
        from src.triagem import classificar
        self.assertNotEqual(classificar(p, hoje=date(2026, 12, 8))["urgencia"], "critica")


class _DB:
    def __init__(self, pautas: List[Dict[str, Any]]) -> None:
        self.pautas = pautas
        self.leituras = 0

    def get_all_pautas(self, incluir_arquivadas: bool = True, **_: Any) -> List[Dict[str, Any]]:
        self.leituras += 1
        return self.pautas


class TestResumo(_Env):
    def _relogio(self, h: int):
        ts = _momento(h).timestamp()
        return lambda: ts

    def test_resumo_uma_vez_por_dia_na_janela(self) -> None:
        pautas = [
            {"id_pauta": "P-1", "titulo_jornalistico": "Obra parada", "data_hora_coleta": "2026-12-15T05:00:00+00:00", "pontuacao_editorial": 70},
            {"id_pauta": "P-2", "titulo_jornalistico": "Antiga", "data_hora_coleta": "2026-12-10T05:00:00+00:00"},
        ]
        rn.guardar_pncp(4, _momento(14))
        enviados: List[Dict[str, Any]] = []
        enviar = lambda db, p: enviados.append(p) or {"enviadas": 1}  # noqa: E731
        db = _DB(pautas)
        self.assertIsNone(rn.resumo_se_hora(lambda: db, enviar, self._relogio(6)))
        self.assertEqual(db.leituras, 0)
        p = rn.resumo_se_hora(lambda: db, enviar, self._relogio(7))
        self.assertEqual(p["title"], "Resumo das 7h: 1 pauta nova e 4 contratos no PNCP")
        self.assertIn("Obra parada", p["body"])
        self.assertIn("novas=P-1", p["url"])
        self.assertIsNone(rn.resumo_se_hora(lambda: db, enviar, self._relogio(8)))
        self.assertEqual(len(enviados), 1)
        self.assertEqual(rn._ler_estado(self.arquivo)["pncp_pendentes"], 0)

    def test_fora_da_janela_nao_le_o_banco(self) -> None:
        db = _DB([])
        self.assertIsNone(rn.resumo_se_hora(lambda: db, lambda d, p: {}, self._relogio(11)))
        self.assertEqual(db.leituras, 0)


if __name__ == "__main__":
    unittest.main()
