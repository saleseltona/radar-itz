"""Triagem em três eixos (src/triagem.py): relevância, urgência e verificação separadas.

Dados fictícios, inspirados em casos reais do feed. Hermético: data fixa e banco temporário.
"""
from __future__ import annotations

import json
import unittest
from datetime import date

from src import triagem
from src.triagem import classificar, extrair_data_fato, tipo_da_fonte
from tests import test_rotas_pesadas as rotas
from tests.test_arquivar_lote import _pauta
from tests.painel_fonte import painel_completo

HOJE = date(2026, 12, 4)
PAGINA = "@pagina_ficticia (https://www.instagram.com/pagina_ficticia/)"
PM = "PM do Maranhão (https://www.instagram.com/pmmaoficial/)"
JORNAL = "Jornal Fictício (https://www.jornalficticio.com.br)"
PREFEITURA = "Portal Oficial da Prefeitura de Imperatriz (imperatriz.ma.gov.br)"


def _p(titulo: str, veiculo: str, publicada: str = "2026-12-04", nivel: str = "N1", **extra) -> dict:
    base = {
        "id_pauta": "T-" + titulo[:10],
        "titulo_jornalistico": titulo,
        "resumo_3_linhas": extra.pop("resumo", ""),
        "veiculo_instituicao": veiculo,
        "fonte_principal": veiculo.split(" (")[0],
        "data_publicacao": publicada,
        "nivel_geografico": nivel,
        "municipio": "Imperatriz" if nivel == "N1" else "",
    }
    base.update(extra)
    return base


class TestTipoDeFonte(unittest.TestCase):
    def test_instagram_oficial_x_pagina_local(self) -> None:
        self.assertEqual(tipo_da_fonte(_p("x", PM)), "oficial")
        self.assertEqual(tipo_da_fonte(_p("x", PAGINA)), "pagina_local")
        self.assertEqual(tipo_da_fonte({"fonte_principal": "@outra_pagina", "veiculo_instituicao": ""}), "pagina_local")

    def test_dominio_oficial_por_sufixo_exato(self) -> None:
        self.assertEqual(tipo_da_fonte(_p("x", PREFEITURA)), "oficial")
        self.assertEqual(tipo_da_fonte({"url_original": "https://www.tjma.jus.br/noticia/1"}), "oficial")
        self.assertEqual(tipo_da_fonte({"url_original": "https://gov.br.golpe.com/x"}), "veiculo")
        self.assertEqual(tipo_da_fonte(_p("x", JORNAL)), "veiculo")


class TestEixosSeparados(unittest.TestCase):
    def test_pista_de_pagina_local_sobre_crime_diz_o_que_falta(self) -> None:
        t = classificar(_p("Homem é preso suspeito de tráfico no bairro Vila Fictícia", PAGINA), HOJE)
        self.assertEqual(t["verificacao"], "pista")
        self.assertTrue(any("Polícia Civil" in f for f in t["falta_confirmar"]))
        self.assertTrue(any("fonte oficial ou veículo" in f for f in t["falta_confirmar"]))

    def test_morte_em_pagina_local_nunca_e_critica(self) -> None:
        pista = classificar(_p("Homem morre após acidente na BR-010 em Imperatriz", PAGINA), HOJE)
        oficial = classificar(_p("Homem morre após acidente na BR-010 em Imperatriz", PM), HOJE)
        self.assertEqual(pista["urgencia"], "hoje")
        self.assertIn("seria crítica, mas só há pista de página local", pista["motivos"])
        self.assertTrue(any("IML" in f for f in pista["falta_confirmar"]))
        self.assertEqual(oficial["urgencia"], "critica")
        self.assertEqual(oficial["verificacao"], "oficial")

    def test_relevante_nao_e_necessariamente_urgente(self) -> None:
        t = classificar(_p("MPMA abre investigação sobre contrato de R$ 2 milhões da Prefeitura de Imperatriz",
                           JORNAL, publicada="2026-11-20", identificadores_documentos="Contrato nº 12/2026"), HOJE)
        self.assertEqual(t["relevancia_faixa"], "Alta")
        self.assertEqual(t["urgencia"], "sem_prazo")
        self.assertEqual(t["tema"], "justica")

    def test_assunto_trivial_fica_baixo_mesmo_local_e_recente(self) -> None:
        for titulo in ("Cachorro sumiu no sábado na Vila Fictícia, quem achar ligar",
                       "O pardal endoidou na avenida fictícia"):
            t = classificar(_p(titulo, PAGINA), HOJE)
            self.assertEqual(t["relevancia_faixa"], "Baixa", titulo)
            self.assertEqual(t["urgencia"], "sem_prazo", titulo)

    def test_fora_da_regiao_e_palavra_imperatriz_solta_ficam_baixas(self) -> None:
        sao_luis = classificar(_p("Polícia recupera carro roubado em São Luís", JORNAL, nivel="N3"), HOJE)
        novela = classificar(_p("Plataforma faz sessão de 'A Imperatriz se Casou'", JORNAL,
                                publicada="2026-11-25", nivel="A_CONFIRMAR"), HOJE)
        self.assertEqual(sao_luis["relevancia_faixa"], "Baixa")
        self.assertIn("ocorrência fora da região", sao_luis["motivos"])
        self.assertEqual(novela["relevancia_faixa"], "Baixa")
        self.assertIn("Local do fato não confirmado.", novela["falta_confirmar"])

    def test_temporal_local_de_veiculo_e_critico(self) -> None:
        t = classificar(_p("Chuva forte deixa rastro de destruição em Imperatriz", JORNAL, publicada="2026-12-03",
                           resumo="Temporal nesta quarta-feira (3) deixou bairros sem energia."), HOJE)
        self.assertEqual((t["relevancia_faixa"], t["urgencia"], t["verificacao"]), ("Alta", "critica", "veiculo"))
        self.assertEqual(t["tema"], "clima")
        self.assertEqual(t["data_fato"], "2026-12-03")

    def test_urgencia_acompanha_o_relogio(self) -> None:
        p = _p("Acidente interdita avenida em Imperatriz", PM, publicada="2026-12-04")
        self.assertIn(classificar(p, HOJE)["urgencia"], ("critica", "hoje"))
        self.assertEqual(classificar(p, date(2026, 12, 20))["urgencia"], "sem_prazo")

    def test_prazo_futuro_no_texto(self) -> None:
        t = classificar(_p("Inscrições para seletivo da saúde terminam em 10 de dezembro", PREFEITURA,
                           publicada="2026-12-01"), HOJE)
        self.assertEqual(t["urgencia"], "semana")
        self.assertEqual(t["data_fato"], "2026-12-10")

    def test_confirmado_pelo_verificador_prevalece(self) -> None:
        t = classificar(_p("Câmara aprova lei", JORNAL, nivel_verificacao="Confirmado"), HOJE)
        self.assertEqual(t["verificacao"], "confirmada")

    def test_nao_altera_a_pauta(self) -> None:
        p = _p("Homem morre após acidente em Imperatriz", PAGINA, pontuacao_editorial=85, prioridade="Alta")
        copia = dict(p)
        classificar(p, HOJE)
        self.assertEqual(p, copia)


class TestDataDoFato(unittest.TestCase):
    def test_formatos_reconhecidos(self) -> None:
        pub = date(2026, 12, 2)
        self.assertEqual(extrair_data_fato("Operação nesta terça-feira (1º) prende dois", pub)[0], "2026-12-01")
        self.assertEqual(extrair_data_fato("Fato ocorrido na sexta-feira (28)", pub)[0], "2026-11-28")
        self.assertEqual(extrair_data_fato("Audiência marcada para 15/12", pub)[0], "2026-12-15")
        self.assertEqual(extrair_data_fato("Sessão de 3 de dezembro de 2026", pub)[0], "2026-12-03")
        # 2/12/2026 é quarta-feira
        self.assertEqual(extrair_data_fato("Acidente na tarde desta segunda-feira no centro", pub)[0], "2026-11-30")
        self.assertEqual(extrair_data_fato("Prisão ocorreu nesta quarta-feira", pub)[0], "2026-12-02")
        self.assertEqual(extrair_data_fato("Na última quarta houve sessão", pub)[0], "2026-11-25")

    def test_sem_data_no_texto_fica_vazio(self) -> None:
        self.assertEqual(extrair_data_fato("Prefeitura anuncia obras no centro", date(2026, 12, 2)), ("", ""))
        t = classificar(_p("Prefeitura anuncia obras no centro", PREFEITURA), HOJE)
        self.assertEqual(t["data_fato"], "")
        self.assertIn("A data do fato não aparece no texto.", t["falta_confirmar"])

    def test_datas_absurdas_sao_ignoradas(self) -> None:
        self.assertEqual(extrair_data_fato("Lei de 12/03/1998 citada", date(2026, 12, 2))[0], "")
        self.assertEqual(extrair_data_fato("Placar 31/45 no jogo", date(2026, 12, 2))[0], "")


class TestRotaPautas(unittest.TestCase):
    setUp_rotas = rotas.TestRotasPesadas.setUp
    tearDown = rotas.TestRotasPesadas.tearDown
    get = rotas.TestRotasPesadas.get

    def setUp(self) -> None:
        self.setUp_rotas()
        self.db.start_execution("EXEC-T", modo="manual")
        trivial = _pauta("P-TRIVIAL")
        trivial.update(titulo_jornalistico="Cachorro sumiu na Vila Fictícia", veiculo_instituicao=PAGINA,
                       url_original="https://www.instagram.com/p/ficticio1/", pontuacao_editorial=95, prioridade="Alta")
        serio = _pauta("P-SERIO")
        serio.update(titulo_jornalistico="MPMA investiga contrato da saúde em Imperatriz", veiculo_instituicao=JORNAL,
                     url_original="https://www.jornalficticio.com.br/mpma", pontuacao_editorial=70, prioridade="Média")
        for p in (trivial, serio):
            p["data_publicacao"] = triagem.hoje_imperatriz().isoformat()
            p["nivel_geografico"] = "N1"
            self.db.insert_pauta(p, "EXEC-T")

    def _json(self, path: str):
        status, _, body = self.get(path)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_toda_pauta_vem_com_triagem(self) -> None:
        for path in ("/api/pautas", "/api/pautas?campos=painel"):
            for p in self._json(path):
                self.assertIn(p["triagem"]["urgencia"], triagem.ROTULOS_URGENCIA)
                self.assertIn(p["triagem"]["verificacao"], triagem.ROTULOS_VERIFICACAO)

    def test_ordem_por_relevancia_corrige_a_nota_antiga(self) -> None:
        ids = [p["id_pauta"] for p in self._json("/api/pautas?sort=relevancia&campos=painel")]
        self.assertEqual(ids, ["P-SERIO", "P-TRIVIAL"])
        antiga = [p["id_pauta"] for p in self._json("/api/pautas?sort=score&campos=painel")]
        self.assertEqual(antiga[0], "P-TRIVIAL")

    def test_leitura_nao_grava_nada(self) -> None:
        antes = {p["id_pauta"]: (p["pontuacao_editorial"], p["prioridade"], p["nivel_verificacao"])
                 for p in self.db.get_all_pautas()}
        self._json("/api/pautas?sort=relevancia")
        depois = {p["id_pauta"]: (p["pontuacao_editorial"], p["prioridade"], p["nivel_verificacao"])
                  for p in self.db.get_all_pautas()}
        self.assertEqual(antes, depois)
        self.assertNotIn("triagem", self.db.get_all_pautas()[0])


class TestPainel(unittest.TestCase):
    def test_painel_mostra_os_tres_eixos_e_mantem_a_nota_antiga(self) -> None:
        html = painel_completo()
        self.assertIn('value="relevancia"', html)
        self.assertIn("function radarSelosTriagem", html)
        self.assertIn('id="modal-triagem"', html)
        self.assertIn("Nota antiga", html)
        self.assertIn("O que falta confirmar", html)


if __name__ == "__main__":
    unittest.main()
