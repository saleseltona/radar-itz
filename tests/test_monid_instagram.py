"""Leitura do Instagram pelo Monid (sem a API da Meta)."""
from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta
from unittest import mock

from src import monid_instagram as mi
from src import token_instagram
from tests import test_coleta_correcoes

CHAVE = "monid_live_segredo123"


def _post(cod: str = "ABC", tipo: str = "image") -> dict:
    return {
        "url": f"https://www.instagram.com/p/{cod}/", "text": "Obra na BR-010\nTrecho em Imperatriz.",
        "mediaType": tipo, "postedAt": "2026-12-25T23:54:53.000Z", "thumbnailUrl": "https://cdn.example/a.jpg",
    }


def _fim(posts=None, http: int = 200, status: str = "COMPLETED") -> dict:
    return {"status": status, "providerResponse": {"httpStatus": http}, "output": {"posts": posts or []}}


class ServidorFalso:
    """Responde como a API: POST /v1/run cria, GET /v1/runs/<id> consulta."""

    def __init__(self, respostas: dict) -> None:
        self.respostas = respostas
        self.posts: list = []

    def __call__(self, metodo, caminho, chave, corpo=None):
        if metodo == "POST":
            perfil = corpo["input"]["body"]["handle"]
            self.posts.append(perfil)
            r = self.respostas[perfil]
            if isinstance(r, Exception):
                raise r
            return {"runId": perfil, "status": "RUNNING"}
        return self.respostas[caminho.rsplit("/", 1)[1]]


class TestClienteMonid(unittest.TestCase):
    def ler(self, respostas, **kw):
        self.api = ServidorFalso(respostas)
        return mi.ler_perfis(list(respostas), CHAVE, chamar=self.api, dormir=lambda s: None, **kw)

    def test_le_varios_perfis_no_formato_da_coleta(self) -> None:
        r = self.ler({"a": _fim([_post()]), "b": _fim([_post("XYZ", "video")])})
        self.assertEqual(r["a"][0]["permalink"], "https://www.instagram.com/p/ABC/")
        self.assertEqual(r["a"][0]["caption"].splitlines()[0], "Obra na BR-010")
        self.assertEqual(r["a"][0]["timestamp"], "2026-12-25T23:54:53.000Z")
        self.assertEqual(r["a"][0]["thumbnail_url"], "https://cdn.example/a.jpg")
        # A Meta gravava vídeo como /reel/: o mesmo endereço evita trazer de volta pauta já coletada.
        self.assertEqual(r["b"][0]["permalink"], "https://www.instagram.com/reel/XYZ/")

    def test_perfil_que_falha_nao_derruba_os_outros(self) -> None:
        r = self.ler({"a": _fim(http=404), "b": _fim([_post()])})
        self.assertIsInstance(r["a"], mi.MonidError)
        self.assertEqual(len(r["b"]), 1)

    def test_chave_recusada_para_de_chamar(self) -> None:
        r = self.ler({"a": mi.MonidError("HTTP 401", afeta_todos=True), "b": _fim([_post()])})
        self.assertEqual(self.api.posts, ["a"])
        self.assertTrue(r["b"].afeta_todos)

    def test_limite_no_meio_aproveita_o_que_ja_foi_pedido(self) -> None:
        r = self.ler({"a": _fim([_post()]), "b": mi.MonidError("HTTP 429", afeta_todos=True)})
        self.assertEqual(len(r["a"]), 1)
        self.assertIsInstance(r["b"], mi.MonidError)

    def test_demora_demais_vira_erro_e_nao_trava(self) -> None:
        t = iter(range(0, 100000, 100))
        r = self.ler({"a": _fim(status="RUNNING")}, relogio=lambda: next(t))
        self.assertIn("não respondeu", str(r["a"]))

    def test_intervalo_cabe_no_limite_gratis(self) -> None:
        self.assertEqual(mi.intervalo_horas(16), 2.0)
        for n in (16, 17, 25, 40):
            self.assertLessEqual(n * 24 / mi.intervalo_horas(n), mi.LEITURAS_POR_DIA)


class TestColetaPeloMonid(unittest.TestCase):
    setUp = test_coleta_correcoes.TestCorrecoesColeta.setUp
    tearDown = test_coleta_correcoes.TestCorrecoesColeta.tearDown
    _count = test_coleta_correcoes.TestCorrecoesColeta._count
    env = {"MONID_API_KEY": CHAVE, "INSTAGRAM_GRAPH_TOKEN": "tok", "INSTAGRAM_BUSINESS_ACCOUNT_ID": "1"}

    def coletar(self, midias):
        with mock.patch.dict(os.environ, self.env), \
                mock.patch("src.search_engine.fetch_recent_media") as meta, \
                mock.patch("src.search_engine.monid_instagram.ler_perfis",
                           side_effect=lambda ps, chave: {p: midias for p in ps}) as ler:
            itens = self.engine.run_instagram_checks("E", self.fontes)
        meta.assert_not_called()
        return itens, ler

    def fonte(self) -> dict:
        return self.db.get_fonte_by_url(self.fontes[0]["url"])

    def test_com_chave_usa_o_monid_e_nao_a_meta(self) -> None:
        itens, _ = self.coletar([mi._midia(_post())])
        self.assertEqual((itens[0]["titulo"], itens[0]["data_publicacao"]), ("Obra na BR-010", "2026-12-25"))
        self.assertIn("Monid", self.fonte()["metodo_acesso"])
        self.assertTrue(self.fonte()["ultima_coleta_sucesso"])

    def test_nao_consulta_de_novo_antes_de_duas_horas(self) -> None:
        self.coletar([])
        _, ler = self.coletar([])
        ler.assert_not_called()
        f = self.fonte()
        f["ultima_consulta"] = (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        self.db.upsert_fonte(f)
        _, ler = self.coletar([])
        ler.assert_called_once()

    def test_recarregar_o_cadastro_nao_zera_o_intervalo(self) -> None:
        # Toda varredura relê o fontes.csv antes de coletar.
        self.coletar([])
        with mock.patch.dict(os.environ, self.env):
            self.sm.load_sources()
        self.assertIn("Ativa", self.fonte()["situacao_funcionamento"])
        _, ler = self.coletar([])
        ler.assert_not_called()

    def test_falha_geral_grava_um_erro_so_e_esconde_a_chave(self) -> None:
        self.coletar(mi.MonidError(f"HTTP 401 {CHAVE}", afeta_todos=True))
        self.assertEqual(self._count("erros_coleta"), 1)
        self.assertNotIn(CHAVE, self.fonte()["erro_identificado"])
        self.assertIn("Falha", self.fonte()["situacao_funcionamento"])

    def test_aviso_do_token_da_meta_fica_calado(self) -> None:
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(token_instagram.MonitorToken().situacao()["nivel"], "sem_token")


if __name__ == "__main__":
    unittest.main()
