"""Feed de pautas em cascata geográfica (src/feed_cascata.py e src/geo_classificador.py).

Herméticos: pautas montadas aqui, banco SQLite temporário, sem rede. Os textos são exemplos
de teste e não existem no banco de produção.
"""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict
from unittest import mock

from src import geo_classificador
from src.config import COLUNAS_HISTORICO_EXECUCOES, COLUNAS_PAUTAS_CSV, FEED_NOTA_MINIMA
from src.database import RadarDatabase
from src.editorial_classifier import EditorialClassifier
from src.exporter import CSVExporter
from src.feed_cascata import atualizar_motivos_fallback, montar_feed, nota_ordenacao
from src.geo_classificador import (
    CAMPO_POR_QUE_IMPORTA,
    avaliar_n4,
    classificar,
    manter_item_da_cascata,
)
from src.search_engine import parse_consulta_rss
from src.config import CONSULTAS_CASCATA
from tests import test_rotas_pesadas as rotas

AGORA = datetime(2026, 11, 30, 12, 0, 0)

# Pautas de teste por nível (título cita o lugar de propósito).
LUGAR = {
    "N1": "Imperatriz",
    "N2a": "Açailândia",
    "N2b": "Porto Franco",
    "N3": "São Luís",
}


def pauta(pid: str, titulo: str, horas: float = 2, nota: int = 70, **extra: Any) -> Dict[str, Any]:
    momento = AGORA - timedelta(hours=horas)
    p = {
        "id_pauta": pid,
        "prioridade": "Média",
        "pontuacao_editorial": nota,
        "justificativa_pontuacao": "x",
        "categoria": "Pautas de serviço público",
        "tema_especifico": "Cidade",
        "titulo_jornalistico": titulo,
        "titulo_normalizado": titulo.lower(),
        "resumo_3_linhas": extra.pop("resumo", "Resumo de teste."),
        "descricao_detalhada": "d",
        "fonte_principal": extra.pop("fonte", "Portal de teste"),
        "url_original": extra.pop("url", f"https://exemplo.test/{pid.lower()}"),
        "veiculo_instituicao": "v",
        "data_publicacao": momento.isoformat(timespec="seconds"),
        "data_acontecimento": momento.date().isoformat(),
        "data_hora_coleta": momento.isoformat(timespec="seconds"),
        "evidencias_verificadas": "n",
        "angulo_jornalistico": "a",
        "publico_afetado": "p",
        "bairros_locais_instituicoes": "",
        "formato_sugerido": "Matéria jornalística",
        "nivel_verificacao": "Parcialmente confirmado",
        "situacao_editorial": "Sugerida",
        "arquivada": False,
    }
    p.update(extra)
    return p


# Assuntos bem diferentes entre si, para a deduplicação por título não juntar pautas de teste.
ASSUNTOS = (
    "Vacinação contra gripe começa nas unidades de saúde de {}",
    "Câmara de {} vota orçamento do próximo ano",
    "Feira do livro reúne escritores em {}",
    "Falta de água atinge bairros de {} desde domingo",
    "Concurso para professores tem edital publicado em {}",
    "Acidente com caminhão interdita avenida em {}",
    "Mercado municipal de {} passa por reforma completa",
    "Polícia prende suspeito de roubo a banco em {}",
    "Chuva forte derruba árvores no centro de {}",
    "Prefeitura de {} anuncia mutirão de cirurgias de catarata",
    "Estudantes de {} vencem olimpíada de matemática",
    "Preço da cesta básica sobe em {} segundo pesquisa",
    "Novo terminal rodoviário de {} é inaugurado",
    "Campanha de doação de sangue mobiliza moradores de {}",
    "Time de futebol de {} garante acesso à primeira divisão",
    "Iluminação de natal é instalada nas praças de {}",
    "Programa de regularização fundiária entrega títulos em {}",
    "Linha de ônibus ganha novos horários em {}",
    "Defensoria pública faz atendimento itinerante em {}",
    "Exposição de fotografia ocupa museu de {}",
)
DESLOCAMENTO = {"N1": 0, "N2a": 5, "N2b": 10, "N3": 15}


def no_nivel(nivel: str, n: int, horas: float = 2, nota: int = 70, prefixo: str = "") -> list:
    return [
        pauta(f"{prefixo or nivel}-{i}", ASSUNTOS[(i - 1 + DESLOCAMENTO[nivel] + len(prefixo)) % len(ASSUNTOS)].format(LUGAR[nivel]), horas, nota)
        for i in range(1, n + 1)
    ]


def n4_aprovada(pid: str = "N4-OK", nota: int = 85) -> Dict[str, Any]:
    # Dois critérios objetivos (infraestrutura regional + norma federal) e ligação explicável.
    return pauta(
        pid,
        "Governo federal publica decreto que libera obras na BR-010",
        nota=nota,
        resumo="Decreto publicado no Diário Oficial da União libera recursos para a BR-010.",
        url="https://www.gov.br/transportes/noticia-teste",
    )


def ids(feed: Dict[str, Any]) -> list:
    return [i["id_pauta"] for i in feed["itens"]]


class TestCascata(unittest.TestCase):
    def feed(self, pautas, **kw):
        kw.setdefault("minimo", 5)
        return montar_feed(pautas, agora=AGORA, **kw)

    def test_n1_suficiente_nao_desce_de_nivel(self) -> None:
        pautas = no_nivel("N1", 6) + no_nivel("N2a", 3) + no_nivel("N3", 2)
        feed = self.feed(pautas)
        self.assertEqual({i["nivel_geografico"] for i in feed["itens"]}, {"N1"})
        self.assertEqual(len(feed["itens"]), 6, "o passo inicial (Imperatriz, 24 h) entra inteiro")
        self.assertFalse(feed["fallback_ativo"])
        self.assertEqual((feed["nivel_usado"], feed["janela_usada_horas"]), ("N1", 24))
        self.assertTrue(all(i["motivo_fallback"] == "" for i in feed["itens"]))

    def test_amplia_janela_para_72h_antes_de_descer(self) -> None:
        pautas = no_nivel("N1", 2) + no_nivel("N1", 3, horas=50, prefixo="N1V") + no_nivel("N2a", 4)
        feed = self.feed(pautas)
        self.assertEqual([i["nivel_geografico"] for i in feed["itens"]], ["N1"] * 5)
        self.assertEqual((feed["nivel_usado"], feed["janela_usada_horas"]), ("N1", 72))
        self.assertTrue(feed["fallback_ativo"])

    def test_n1_vazio_completa_com_n2_so_ate_o_minimo(self) -> None:
        pautas = no_nivel("N2a", 3) + no_nivel("N2b", 4) + no_nivel("N3", 3)
        feed = self.feed(pautas)
        niveis = [i["nivel_geografico"] for i in feed["itens"]]
        self.assertEqual(niveis, ["N2a"] * 3 + ["N2b"] * 2)
        self.assertEqual(feed["nivel_usado"], "N2b")
        self.assertTrue(feed["atingiu_minimo"])
        self.assertIn("Imperatriz teve 0", feed["motivo_fallback"])
        self.assertTrue(all(i["motivo_fallback"].startswith("Fallback") for i in feed["itens"]))

    def test_n1_e_n2_vazios_usam_n3(self) -> None:
        pautas = no_nivel("N3", 7)
        feed = self.feed(pautas)
        self.assertEqual(len(feed["itens"]), 5)
        self.assertEqual({i["nivel_geografico"] for i in feed["itens"]}, {"N3"})
        self.assertEqual(feed["nivel_usado"], "N3")
        self.assertEqual(feed["contagem_por_nivel"]["N3"], 5)

    def test_tudo_vazio_com_n4_aprovado(self) -> None:
        feed = self.feed([n4_aprovada()])
        self.assertEqual(ids(feed), ["N4-OK"])
        item = feed["itens"][0]
        self.assertEqual(item["nivel_geografico"], "N4")
        self.assertGreaterEqual(len(item["criterios_n4"]), 2)
        self.assertTrue(item[CAMPO_POR_QUE_IMPORTA])
        self.assertEqual(feed["nivel_usado"], "N4")
        self.assertFalse(feed["atingiu_minimo"])

    def test_n4_reprovado(self) -> None:
        so_um_criterio = pauta("N4-1", "Ministério da Saúde lança campanha nacional", nota=90,
                               resumo="Campanha de vacinação em todo o Brasil.")
        sem_ligacao = pauta("N4-2", "Governo federal publica portaria sobre vacinação em todo o Brasil",
                            nota=90, resumo="Portaria publicada no Diário Oficial da União. Prazo até março.")
        nota_baixa = n4_aprovada("N4-3", nota=70)
        feed = self.feed([so_um_criterio, sem_ligacao, nota_baixa])
        self.assertEqual(ids(feed), [])
        motivos = {i["id_pauta"]: i["motivo"] for i in feed["invalidas"]}
        self.assertIn("mínimo 2", motivos["N4-1"])
        self.assertIn(CAMPO_POR_QUE_IMPORTA, motivos["N4-2"])
        self.assertIn("nota 70", motivos["N4-3"])
        # Na coleta das consultas regionais, o N4 reprovado nem entra.
        manter, _, motivo = manter_item_da_cascata({"titulo": so_um_criterio["titulo_jornalistico"],
                                                     "conteudo_integral": so_um_criterio["resumo_3_linhas"]})
        self.assertFalse(manter)
        self.assertIn("N4 reprovado", motivo)

    def test_duplicidade_entre_niveis_fica_o_mais_proximo(self) -> None:
        local = pauta("DUP-N1", "Ponte sobre o Rio Tocantins em Imperatriz é interditada", nota=70)
        estadual = pauta("DUP-N3", "Ponte sobre o Rio Tocantins em São Luís é interditada", nota=90)
        feed = self.feed([local, estadual] + no_nivel("N3", 1, prefixo="OUTRA"))
        self.assertIn("DUP-N1", ids(feed))
        self.assertNotIn("DUP-N3", ids(feed))
        self.assertEqual(feed["duplicadas_removidas"][0]["duplicada_de"], "DUP-N1")

    def test_mesma_url_em_niveis_diferentes(self) -> None:
        a = pauta("U-1", "Prefeitura de Imperatriz anuncia mutirão", url="https://exemplo.test/mesma")
        b = pauta("U-2", "Mutirão de saúde no Maranhão", url="https://exemplo.test/mesma")
        self.assertEqual(ids(self.feed([a, b])), ["U-1"])

    def test_fallback_nao_traz_de_volta_fato_arquivado(self) -> None:
        arquivada = pauta("ARQ-N1", "Ponte sobre o Rio Tocantins em Imperatriz é interditada", arquivada=True)
        copia_n3 = pauta("COPIA-N3", "Ponte sobre o Rio Tocantins em São Luís é interditada", nota=90)
        feed = self.feed([arquivada, copia_n3] + no_nivel("N3", 2))
        self.assertNotIn("ARQ-N1", ids(feed))
        self.assertNotIn("COPIA-N3", ids(feed))
        self.assertEqual(len(feed["itens"]), 2)

    def test_arquivadas_nunca_aparecem(self) -> None:
        todas = [dict(p, arquivada=True) for p in no_nivel("N1", 3) + no_nivel("N3", 3)]
        feed = self.feed(todas)
        self.assertEqual(feed["itens"], [])
        self.assertEqual(feed["pautas_validas"], 0)

    def test_escopo_incerto_fica_no_fim_e_nao_conta(self) -> None:
        incerta = pauta("INC-1", "Feira de artesanato reúne expositores neste sábado", nota=95)
        self.assertEqual(classificar(incerta)["nivel_geografico"], "A_CONFIRMAR")
        feed = self.feed(no_nivel("N1", 2) + [incerta])
        self.assertEqual(ids(feed)[-1], "INC-1")
        self.assertEqual(feed["pautas_validas"], 2)
        ultimo = feed["itens"][-1]
        self.assertEqual(ultimo["escopo"], "Escopo a confirmar")
        self.assertFalse(ultimo["conta_para_minimo"])
        self.assertEqual(feed["contagem_por_nivel"]["A_CONFIRMAR"], 1)

    def test_emergencia_sempre_no_topo(self) -> None:
        emerg = pauta("EMERG", "Alerta vermelho de enchente em Açailândia", nota=60,
                      prioridade="Emergência", emergencia_sinalizada=1, horas=60)
        feed = self.feed(no_nivel("N1", 6) + [emerg])
        self.assertEqual(ids(feed)[0], "EMERG")
        self.assertTrue(feed["itens"][0]["emergencia"])

    def test_nota_editorial_nao_muda_e_valida_a_partir_de_55(self) -> None:
        pautas = no_nivel("N1", 1, nota=54) + no_nivel("N1", 1, nota=55, prefixo="OK")
        originais = [p["pontuacao_editorial"] for p in pautas]
        feed = self.feed(pautas)
        self.assertEqual(FEED_NOTA_MINIMA, 55)
        self.assertEqual(ids(feed), ["OK-1"])
        self.assertEqual([p["pontuacao_editorial"] for p in pautas], originais)
        self.assertEqual(feed["itens"][0]["nota_editorial"], 55)
        # O score de 0 a 100 continua o mesmo do classificador editorial.
        total, prioridade, _, _ = EditorialClassifier.calculate_score({"pontuacao_base": {}})
        self.assertEqual((total, prioridade), (79, "Média"))

    def test_proximidade_e_bonus_so_ordenam(self) -> None:
        self.assertEqual(nota_ordenacao(80, "N1", False), 80)
        self.assertEqual(nota_ordenacao(80, "N3", False), 52)
        self.assertEqual(nota_ordenacao(80, "N3", True), 60)
        self.assertEqual(nota_ordenacao(100, "N1", True), 100)

    def test_minimo_configuravel_por_variavel(self) -> None:
        pautas = no_nivel("N2a", 4)
        self.assertEqual(len(self.feed(pautas, minimo=2)["itens"]), 2)
        self.assertEqual(len(self.feed(pautas, minimo=3)["itens"]), 3)

    def test_fora_das_72h_nao_entra(self) -> None:
        self.assertEqual(self.feed(no_nivel("N1", 3, horas=80))["itens"], [])


class TestClassificador(unittest.TestCase):
    def test_camada_municipio_titulo_manda(self) -> None:
        g = classificar({"titulo": "Prefeitura de São Luís lança edital", "conteudo_integral": "Imperatriz também"})
        self.assertEqual((g["nivel_geografico"], g["municipio"], g["camada"]), ("N3", "São Luís", "municipio"))
        self.assertTrue(g["ligacao_local"], "cita Imperatriz no texto: ganha bônus de ligação local")

    def test_camada_municipio_corpo_mais_proximo(self) -> None:
        g = classificar({"titulo": "Obra de drenagem começa segunda", "conteudo_integral": "Em João Lisboa e Açailândia."})
        self.assertEqual(g["nivel_geografico"], "N2a")

    def test_camada_palavra_chave(self) -> None:
        g = classificar({"titulo": "Assembleia Legislativa aprova projeto", "conteudo_integral": "Votação nesta terça."})
        self.assertEqual((g["nivel_geografico"], g["camada"]), ("N3", "palavra_chave"))

    def test_camada_fonte_oficial(self) -> None:
        g = classificar({"titulo": "Vacinação nas UBS neste sábado", "url": "https://www.imperatriz.ma.gov.br/x"})
        self.assertEqual((g["nivel_geografico"], g["camada"]), ("N1", "fonte"))

    def test_fonte_nao_confiavel_vira_escopo_a_confirmar(self) -> None:
        g = classificar({"titulo": "Feira de artesanato neste sábado", "fonte_nome": "O Progresso"})
        self.assertEqual(g["nivel_geografico"], "A_CONFIRMAR")
        self.assertIn("Só a fonte", g["motivo_escopo"])

    def test_palavra_chave_contra_fonte_oficial_e_duvida(self) -> None:
        g = classificar({"titulo": "Governo federal anuncia programa", "url": "https://imperatriz.ma.gov.br/y"})
        self.assertEqual(g["nivel_geografico"], "A_CONFIRMAR")

    def test_falsos_positivos(self) -> None:
        g = classificar({"titulo": "Imperatriz Leopoldinense anuncia samba-enredo", "conteudo_integral": "No Rio."})
        self.assertNotEqual(g["nivel_geografico"], "N1")
        g2 = classificar({"titulo": "Trecho estreito da rua causa congestionamento"})
        self.assertNotEqual(g2["municipio"], "Estreito")

    def test_csv_editavel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "m.csv"
            with open(caminho, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["municipio", "uf", "nivel", "variantes", "nome_sozinho_vale", "observacao"])
                w.writerow(["Imperatriz", "MA", "N1", "", "sim", ""])
                w.writerow(["Cidade Teste", "MA", "N2b", "cid teste", "sim", ""])
            with mock.patch.object(geo_classificador, "MUNICIPIOS_NIVEIS_CSV_PATH", caminho):
                g = classificar({"titulo": "Cid Teste inaugura praça"})
        self.assertEqual((g["nivel_geografico"], g["municipio"]), ("N2b", "Cidade Teste"))

    def test_csv_do_repositorio_tem_os_niveis(self) -> None:
        niveis = {nivel for _, nivel, _ in geo_classificador.carregar_municipios()}
        self.assertEqual(niveis, {"N1", "N2a", "N2b", "N3"})

    def test_n4_campo_obrigatorio_pode_vir_preenchido(self) -> None:
        item = {"titulo": "Governo federal sanciona lei de alerta sobre golpe", "conteudo_integral": "Vale em todo o país.",
                CAMPO_POR_QUE_IMPORTA: "Golpe atinge aposentados atendidos pelo INSS de Imperatriz."}
        r = avaliar_n4(item)
        self.assertTrue(r["aprovado"], r)

    def test_consulta_regional_descarta_incerto_e_mantem_regional(self) -> None:
        xml = """<rss><channel>
          <item><title>Açailândia abre vagas na saúde - Portal</title><link>https://exemplo.test/a</link>
            <description>Seletivo em Açailândia.</description><pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate></item>
          <item><title>Show gratuito neste sábado - Portal</title><link>https://exemplo.test/b</link>
            <description>Evento na praça.</description><pubDate>Mon, 30 Nov 2026 10:00:00 GMT</pubDate></item>
        </channel></rss>"""
        itens = parse_consulta_rss(xml, CONSULTAS_CASCATA[0])
        self.assertEqual([i["url"] for i in itens], ["https://exemplo.test/a"])
        # Consulta de Imperatriz continua com o filtro estrito de sempre.
        self.assertEqual(parse_consulta_rss(xml, "Imperatriz hoje"), [])


class TestBancoEExportacao(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = RadarDatabase(Path(self.tmp.name) / "c.db")
        self.db.start_execution("EXEC-C", modo="manual")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_campos_novos_gravados_e_exportados(self) -> None:
        p = pauta("C-1", "Obra em Açailândia", nivel_geografico="N2a", municipio="Açailândia")
        p["data_hora_coleta"] = datetime.now().isoformat(timespec="seconds")
        p["data_publicacao"] = datetime.now().date().isoformat()
        self.db.insert_pauta(p, "EXEC-C")
        todas = self.db.get_all_pautas(incluir_arquivadas=True)
        feed = montar_feed(todas, minimo=3)
        self.assertEqual(atualizar_motivos_fallback(self.db, todas, feed), 1)
        gravada = self.db.get_all_pautas()[0]
        self.assertEqual(gravada["nivel_geografico"], "N2a")
        self.assertEqual(gravada["municipio"], "Açailândia")
        self.assertTrue(gravada["motivo_fallback"].startswith("Fallback"))
        # Segunda rodada sem mudança não regrava nada.
        self.assertEqual(atualizar_motivos_fallback(self.db, self.db.get_all_pautas(), feed), 0)

        self.db.finish_execution("EXEC-C", 1, 0, 1, 1, 0, 0, 0, 1.0, cascata=feed)
        saida = Path(self.tmp.name) / "out"
        exp = CSVExporter(self.db, saida)
        caminho = exp.export_historico_execucoes()
        with open(caminho, encoding="utf-8-sig") as f:
            linha = next(csv.DictReader(f))
        self.assertEqual(linha["nivel_geografico_usado"], "N2a")
        self.assertEqual(linha["janela_horas_usada"], "24")
        self.assertEqual(linha["pautas_validas_feed"], "1")
        for col in ("nivel_geografico_usado", "janela_horas_usada", "pautas_validas_feed"):
            self.assertIn(col, COLUNAS_HISTORICO_EXECUCOES)
        for col in ("nivel_geografico", "municipio", "motivo_fallback"):
            self.assertIn(col, COLUNAS_PAUTAS_CSV)
        exp.export_pautas_novas(self.db.get_all_pautas())
        with open(saida / "pautas_novas.csv", encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.DictReader(f))["nivel_geografico"], "N2a")

    def test_banco_antigo_ganha_colunas(self) -> None:
        import sqlite3
        caminho = Path(self.tmp.name) / "antigo.db"
        with sqlite3.connect(caminho) as conn:
            conn.execute("CREATE TABLE pautas (id_pauta TEXT PRIMARY KEY, imagem_capa TEXT DEFAULT '')")
            conn.execute("CREATE TABLE execucoes (id_execucao TEXT PRIMARY KEY)")
        try:
            RadarDatabase(caminho)
        except sqlite3.OperationalError:
            pass  # o banco de mentira não tem as outras tabelas; só importam as colunas
        with sqlite3.connect(caminho) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(pautas)")}
            cols_exec = {r[1] for r in conn.execute("PRAGMA table_info(execucoes)")}
        self.assertTrue({"nivel_geografico", "municipio", "motivo_fallback"} <= cols)
        self.assertIn("nivel_geografico_usado", cols_exec)

    def test_migracao_supabase_tem_os_campos(self) -> None:
        sql = (Path(__file__).resolve().parent.parent / "supabase" / "migrations"
               / "20261130_feed_cascata_geografica.sql").read_text(encoding="utf-8")
        for col in ("nivel_geografico", "municipio", "motivo_fallback", "nivel_geografico_usado"):
            self.assertIn(f"ADD COLUMN IF NOT EXISTS {col}", sql)


class TestRotaCascata(unittest.TestCase):
    setUp_rotas = rotas.TestRotasPesadas.setUp
    tearDown = rotas.TestRotasPesadas.tearDown
    get = rotas.TestRotasPesadas.get

    def setUp(self) -> None:
        self.setUp_rotas()
        self.db.start_execution("EXEC-R", modo="manual")
        agora = datetime.now()
        titulos = ("Hospital de Açailândia amplia leitos", "Imperatriz abre matrículas na rede municipal",
                   "São Luís recebe festival de música")
        for i, titulo in enumerate(titulos, start=1):
            p = pauta(f"R-{i}", titulo)
            p["data_publicacao"] = agora.date().isoformat()
            p["data_hora_coleta"] = agora.isoformat(timespec="seconds")
            self.db.insert_pauta(p, "EXEC-R")
        self.db.arquivar_pauta("R-3")

    def test_rota_devolve_feed_sem_arquivadas(self) -> None:
        status, _, body = self.get("/api/pautas/cascata?minimo=2")
        self.assertEqual(status, 200)
        dados = json.loads(body)
        self.assertEqual(ids(dados), ["R-2", "R-1"])
        self.assertEqual(dados["minimo"], 2)
        self.assertEqual(dados["contagem_por_nivel"]["N1"], 1)
        self.assertTrue(dados["fallback_ativo"])

    def test_pautas_painel_traz_selo_de_escopo(self) -> None:
        status, _, body = self.get("/api/pautas?campos=painel")
        self.assertEqual(status, 200)
        escopos = {p["id_pauta"]: p["escopo"] for p in json.loads(body)}
        self.assertEqual(escopos["R-1"], "Região Tocantina · Açailândia")
        self.assertEqual(escopos["R-2"], "Imperatriz")


if __name__ == "__main__":
    unittest.main()


class TestInterfaceCascata(unittest.TestCase):
    def test_painel_tem_chips_aviso_selo_e_script(self) -> None:
        from tests.painel_fonte import painel_completo, STATIC
        html = painel_completo()
        for trecho in ('id="geo-chips"', 'id="geo-fallback-banner"', "/static/radar_cascata.css",
                       "/static/painel/painel_cascata.js", "radarSeloEscopo(p)", "radarGeoFiltrar(source)",
                       "/api/pautas/cascata", "radarGeoVazio(container)"):
            self.assertIn(trecho, html)
        css = (STATIC / "radar_cascata.css").read_text(encoding="utf-8")
        self.assertIn("@media (max-width: 768px)", css)


class TestClassificadorPrioridades(unittest.TestCase):
    def test_palavra_chave_estadual_no_titulo_vence_municipio_no_corpo(self) -> None:
        g = classificar({"titulo": "Governo do Maranhão anuncia concurso para a PM",
                         "conteudo_integral": "Provas em São Luís e Imperatriz."})
        self.assertEqual(g["nivel_geografico"], "N3")
        self.assertTrue(g["ligacao_local"])

    def test_fonte_oficial_vence_palavra_chave_so_no_corpo(self) -> None:
        g = classificar({"titulo": "Semus faz mutirão de vacinação", "conteudo_integral": "Ação do Dia Nacional da Vacinação.",
                         "url": "https://imperatriz.ma.gov.br/noticias/x"})
        self.assertEqual((g["nivel_geografico"], g["camada"]), ("N1", "fonte"))

    def test_nacional_no_titulo_nao_vence_municipio_no_corpo(self) -> None:
        g = classificar({"titulo": "Festival nacional de quadrilhas começa sexta", "conteudo_integral": "Na Beira-Rio de Imperatriz."})
        self.assertEqual(g["nivel_geografico"], "N1")


class TestDeduplicacaoRapida(unittest.TestCase):
    """Os atalhos antes do difflib são limites superiores exatos: nunca mudam o resultado."""

    def test_atalhos_iguais_ao_difflib(self) -> None:
        import difflib
        import random

        from src.feed_cascata import SIMILARIDADE_DUPLICADA, _assinatura, _mesmo_fato_assinado

        random.seed(7)
        palavras = "prefeitura imperatriz obra rua bairro hospital chuva alagamento camara vereador contrato escola".split()
        titulos = [" ".join(random.choice(palavras) for _ in range(random.randint(2, 9))) for _ in range(150)]
        assin = [_assinatura({"titulo_jornalistico": t}) for t in titulos]
        for i in range(len(titulos)):
            for j in range(len(titulos)):
                esperado = difflib.SequenceMatcher(None, titulos[i], titulos[j]).ratio() >= SIMILARIDADE_DUPLICADA
                self.assertEqual(_mesmo_fato_assinado(assin[i], assin[j]), esperado, (titulos[i], titulos[j]))
