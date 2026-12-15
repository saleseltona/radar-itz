import unittest
from datetime import datetime

from src import status_fontes as sf

AGORA = datetime(2026, 12, 15, 12, 0, 0)


def fonte(**kw):
    base = {"nome": "F", "situacao_funcionamento": "Ativa e acessível", "ultima_consulta": "2026-12-15T11:40:00",
            "ultima_coleta_sucesso": "2026-12-15T11:40:00", "erro_identificado": ""}
    base.update(kw)
    return base


class StatusFontesTest(unittest.TestCase):
    def test_ok(self):
        st = sf.classificar(fonte(), AGORA)
        self.assertEqual((st["estado"], st["rotulo"]), ("ok", "Funcionando"))
        self.assertIn("há 20 min", st["detalhe"])

    def test_falha_com_erro_mostra_ultimo_sucesso(self):
        st = sf.classificar(fonte(situacao_funcionamento="Falha na Graph API", ultima_coleta_sucesso="2026-12-12T17:00:00",
                                  erro_identificado="API access blocked."), AGORA)
        self.assertEqual(st["estado"], "falhando")
        self.assertIn("Último sucesso há 2 dias", st["detalhe"])
        self.assertIn("API access blocked.", st["detalhe"])

    def test_sucesso_antigo_e_falha_mesmo_com_texto_ativa(self):
        # Texto "Ativa" sobrou de antes, mas a última consulta não teve sucesso.
        st = sf.classificar(fonte(ultima_coleta_sucesso="2026-12-14T10:00:00"), AGORA)
        self.assertEqual(st["estado"], "falhando")

    def test_copia_verificada_conta_como_falha(self):
        st = sf.classificar(fonte(situacao_funcionamento="Link fora do ar (usando cópia verificada)",
                                  ultima_coleta_sucesso="2026-12-10T10:00:00", erro_identificado="HTTP 404"), AGORA)
        self.assertEqual(st["estado"], "falhando")

    def test_parada(self):
        st = sf.classificar(fonte(ultima_consulta="2026-12-15T05:00:00", ultima_coleta_sucesso="2026-12-15T05:00:00"), AGORA)
        self.assertEqual(st["estado"], "parada")
        self.assertIn("há 7 h", st["detalhe"])

    def test_aguardando_e_nunca(self):
        self.assertEqual(sf.classificar(fonte(situacao_funcionamento="Aguardando credencial (Meta Graph API)",
                                              ultima_coleta_sucesso=""), AGORA)["estado"], "aguardando")
        self.assertEqual(sf.classificar(fonte(ultima_consulta="", ultima_coleta_sucesso="",
                                              situacao_funcionamento="Cadastrada"), AGORA)["estado"], "nunca")

    def test_ordem_e_resumo(self):
        lista = sf.com_status([fonte(nome="A"), fonte(nome="B", erro_identificado="x", ultima_coleta_sucesso=""),
                               fonte(nome="C", ultima_consulta="2026-12-14T00:00:00")], AGORA)
        self.assertEqual([f["nome"] for f in lista], ["B", "C", "A"])
        r = sf.resumo(lista)
        self.assertEqual((r["ok"], r["falhando"], r["parada"], r["total"]), (1, 1, 1, 3))

    def test_data_com_fuso(self):
        st = sf.classificar(fonte(ultima_consulta="2026-12-15T11:50:00+00:00",
                                  ultima_coleta_sucesso="2026-12-15T11:50:00Z"), AGORA)
        self.assertEqual(st["estado"], "ok")


if __name__ == "__main__":
    unittest.main()
