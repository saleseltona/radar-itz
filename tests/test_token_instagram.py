import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from src import token_instagram as ti

FUSO = ti.FUSO_LOCAL


def ts_local(ano, mes, dia, hora=10):
    return datetime(ano, mes, dia, hora, 0, tzinfo=FUSO).timestamp()


class ClassificarTest(unittest.TestCase):
    def setUp(self):
        self.agora = datetime(2027, 2, 1, 12, 0, tzinfo=FUSO)

    def test_niveis(self):
        self.assertEqual(ti.classificar(self.agora + timedelta(days=30), self.agora)["nivel"], "ok")
        self.assertEqual(ti.classificar(self.agora + timedelta(days=14), self.agora)["nivel"], "atencao")
        self.assertEqual(ti.classificar(self.agora + timedelta(days=3), self.agora)["nivel"], "critico")
        self.assertEqual(ti.classificar(self.agora - timedelta(minutes=1), self.agora)["nivel"], "vencido")
        self.assertEqual(ti.classificar(None, self.agora)["nivel"], "ok")

    def test_mensagens(self):
        self.assertIn("vence em 5 dias", ti.mensagem({"nivel": "atencao", "dias_restantes": 5}))
        self.assertIn("amanhã", ti.mensagem({"nivel": "critico", "dias_restantes": 1}))
        self.assertIn("hoje", ti.mensagem({"nivel": "critico", "dias_restantes": 0}))
        self.assertIn("venceu", ti.mensagem({"nivel": "vencido", "dias_restantes": -1}))


class ConsultarMetaTest(unittest.TestCase):
    def test_le_expires_at_e_nao_vaza_token(self):
        urls = []
        venc = int(datetime(2027, 2, 13, tzinfo=timezone.utc).timestamp())

        def abrir(url, timeout):
            urls.append(url)
            return {"data": {"is_valid": True, "expires_at": venc}}

        self.assertEqual(ti.consultar_meta("EAAteste", abrir).year, 2027)
        self.assertIn("/debug_token?", urls[0])

    def test_nunca_vence(self):
        self.assertIsNone(ti.consultar_meta("EAA", lambda u, t: {"data": {"is_valid": True, "expires_at": 0}}))

    def test_erro_vira_runtime(self):
        with self.assertRaises(RuntimeError):
            ti.consultar_meta("EAA", lambda u, t: {"error": {"message": "Invalid OAuth"}})


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.arq = os.path.join(self.dir, "aviso.txt")
        self.agora = ts_local(2027, 2, 6, 10)
        self.chamadas = 0
        venc = datetime(2027, 2, 13, 18, 0, tzinfo=FUSO).timestamp()  # 7 dias depois

        def abrir(url, timeout):
            self.chamadas += 1
            return {"data": {"is_valid": True, "expires_at": int(venc)}}

        self.mon = ti.MonitorToken(abrir=abrir, relogio=lambda: self.agora, arquivo_aviso=self.arq)
        self.env = mock.patch.dict(os.environ, {"INSTAGRAM_GRAPH_TOKEN": "EAAx", "INSTAGRAM_TOKEN_EXPIRA_EM": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_situacao_sem_token(self):
        with mock.patch.dict(os.environ, {"INSTAGRAM_GRAPH_TOKEN": ""}):
            self.assertEqual(self.mon.situacao()["nivel"], "sem_token")

    def test_situacao_e_cache(self):
        s = self.mon.situacao()
        self.assertEqual((s["nivel"], s["dias_restantes"], s["origem"]), ("atencao", 7, "meta"))
        self.assertNotIn("EAAx", str(s))
        self.mon.situacao()
        self.assertEqual(self.chamadas, 1)

    def test_variavel_tem_preferencia(self):
        with mock.patch.dict(os.environ, {"INSTAGRAM_TOKEN_EXPIRA_EM": "2027-02-08"}):
            s = self.mon.situacao(forcar=True)
        self.assertEqual((s["origem"], s["dias_restantes"], s["nivel"]), ("variavel", 2, "critico"))
        self.assertEqual(self.chamadas, 0)

    def test_falha_vira_desconhecido(self):
        mon = ti.MonitorToken(abrir=lambda u, t: {"error": {"message": "x"}}, relogio=lambda: self.agora,
                              arquivo_aviso=self.arq)
        self.assertEqual(mon.situacao()["nivel"], "desconhecido")

    def test_aviso_uma_vez_por_dia(self):
        enviados = []
        enviar = lambda db, payload: enviados.append(payload) or {"ok": 1}
        self.assertIsNotNone(ti.avisar_se_preciso(lambda: None, self.mon, enviar))
        self.assertIsNone(ti.avisar_se_preciso(lambda: None, self.mon, enviar))
        self.assertEqual(len(enviados), 1)
        self.assertIn("7 dias", enviados[0]["body"])

    def test_sem_aviso_antes_das_9h(self):
        self.agora = ts_local(2027, 2, 6, 7)
        self.assertIsNone(self.mon.aviso_do_dia())

    def test_sem_aviso_em_dia_fora_da_lista(self):
        self.agora = ts_local(2027, 2, 8, 10)  # faltam 5 dias
        self.assertIsNone(self.mon.aviso_do_dia())

    def test_vencido_avisa_todo_dia(self):
        self.agora = ts_local(2027, 2, 20, 10)
        self.assertEqual(self.mon.aviso_do_dia()["title"], "Token do Instagram vencido")


if __name__ == "__main__":
    unittest.main()
