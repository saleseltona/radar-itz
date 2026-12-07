"""Varredura lê a tabela de pautas inteira uma vez por ciclo (tráfego de saída do Supabase).

Hermético: SQLite temporário para o ciclo completo e um PostgREST falso para o Supabase.
Confere que o resultado continua igual ao de reler a tabela inteira.
"""
from __future__ import annotations

import json
import tempfile
import time
import unittest
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import main
from src.database import RadarDatabase
from src.pautas_ciclo import PautasDoCiclo
from src.supabase_store import SupabaseDatabase, SupabaseRestClient


def _item(titulo: str, url: str, fonte: str, texto: str) -> Dict[str, Any]:
    hoje = datetime.now().strftime("%Y-%m-%d")
    return {
        "titulo": titulo,
        "url": url,
        "fonte_nome": fonte,
        "veiculo_instituicao": fonte,
        "data_publicacao": hoje,
        "data_acontecimento": hoje,
        "conteudo_integral": texto,
        "categoria_sugerida": "Pautas de serviço público",
    }


TEXTO = (
    "A Prefeitura de Imperatriz anunciou nesta semana a reforma da Unidade Básica de Saúde do bairro "
    "Santa Rita, com investimento de R$ 1,2 milhão. A obra deve durar quatro meses, segundo a Secretaria "
    "Municipal de Saúde, e o atendimento será transferido provisoriamente para a escola municipal vizinha."
)


class ContaLeituras:
    """Embrulha o banco e conta as leituras completas da tabela de pautas."""

    def __init__(self, db: Any) -> None:
        self._db = db
        self.leituras_completas = 0

    def get_all_pautas(self, *args, **kwargs):
        self.leituras_completas += 1
        return self._db.get_all_pautas(*args, **kwargs)

    def __getattr__(self, nome: str):
        return getattr(self._db, nome)


class TestCicloLeUmaVez(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.db = RadarDatabase(self.base / "t.db")
        (self.base / "fontes.csv").write_text("nome,tipo,url,prioridade,temas\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _ciclo(self, banco: Any, itens: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        capturado: Dict[str, Any] = {}

        def clipping(_self, **kw):
            capturado["pautas"] = kw["pautas_selecionadas"]
            return self.base / "out" / "clipping.md"

        with mock.patch.object(main, "get_database", return_value=banco), \
                mock.patch.object(main, "has_network", return_value=True), \
                mock.patch.object(main, "FONTES_CSV_PATH", self.base / "fontes.csv"), \
                mock.patch.object(main, "OUTPUT_DIR", self.base / "out"), \
                mock.patch.object(main.ReportGenerator, "generate_clipping", clipping), \
                mock.patch.object(
                    main.SearchEngine, "execute_queries",
                    return_value={"itens_coletados": itens, "relatorio_consultas": []},
                ):
            main.run_radar_cycle(modo="web")
        return capturado["pautas"]

    def test_um_ciclo_le_a_tabela_inteira_uma_vez_e_fica_igual_ao_banco(self) -> None:
        # 1º ciclo cria pautas; a redação arquiva uma; 2º ciclo traz pauta nova e repetidas.
        self._ciclo(self.db, [
            _item("Prefeitura reforma UBS do Santa Rita em Imperatriz", "https://a.example.br/ubs", "Portal A", TEXTO),
            _item("Câmara de Imperatriz aprova orçamento de 2027", "https://a.example.br/orc",
                  "Portal A", TEXTO.replace("Unidade Básica", "Câmara Municipal")),
        ])
        antes = self.db.get_all_pautas()
        self.assertGreaterEqual(len(antes), 1)
        camara = next(p for p in antes if "Câmara" in p["titulo_jornalistico"])
        self.db.arquivar_pauta(camara["id_pauta"], "teste")
        time.sleep(1.1)  # o id da execução tem resolução de 1 s

        contador = ContaLeituras(self.db)
        lista_do_ciclo = self._ciclo(contador, [
            # mesma URL de uma pauta existente, outra fonte: consolidação (grava na pauta antiga)
            _item("Prefeitura reforma UBS do Santa Rita em Imperatriz", "https://a.example.br/ubs",
                  "Portal B", TEXTO + " A licitação foi publicada no Diário Oficial do Município."),
            _item("Imperatriz abre inscrições para curso de bombeiro civil", "https://b.example.br/curso",
                  "Portal B", TEXTO.replace("reforma da Unidade Básica", "abertura de inscrições do curso")),
        ])

        self.assertEqual(contador.leituras_completas, 1, "a varredura voltou a baixar a tabela inteira")
        do_banco = self.db.get_all_pautas()
        self.assertEqual([p["id_pauta"] for p in lista_do_ciclo], [p["id_pauta"] for p in do_banco])
        self.assertEqual(lista_do_ciclo, do_banco, "lista do ciclo difere de uma releitura completa")
        self.assertTrue(any(p["arquivada"] for p in lista_do_ciclo))
        ubs = next(p for p in lista_do_ciclo if p["url_original"] == "https://a.example.br/ubs")
        self.assertIn("Portal B", ubs.get("fontes_complementares", ""), "consolidação não refletida na lista")


class PostgrestFalso:
    def __init__(self) -> None:
        self.tabelas = {
            "pautas": [
                {"id_pauta": "P1", "titulo_jornalistico": "A", "data_publicacao": "2026-12-01", "pontuacao_editorial": 70},
                {"id_pauta": "P2", "titulo_jornalistico": "B", "data_publicacao": "2026-12-02", "pontuacao_editorial": 60},
            ],
            "pautas_arquivadas": [{"id_pauta": "P2", "motivo": "teste", "atualizado_em": "2026-12-03T10:00:00"}],
        }
        self.gets: List[Dict[str, str]] = []

    def __call__(self, method, url, headers, body, timeout):
        partes = urllib.parse.urlparse(url)
        tabela = partes.path.rsplit("/", 1)[-1]
        params = dict(urllib.parse.parse_qsl(partes.query))
        if method != "GET":
            return 204, {}, b""
        self.gets.append(dict(params, _tabela=tabela))
        rows = self.tabelas.get(tabela, [])
        filtro = params.get("id_pauta", "")
        if filtro.startswith("in.("):
            ids = {x.strip('"') for x in filtro[4:-1].split(",")}
            rows = [r for r in rows if r["id_pauta"] in ids]
        return 200, {}, json.dumps(rows).encode()

    def leituras_completas(self) -> int:
        return sum(1 for g in self.gets if g["_tabela"] == "pautas" and "id_pauta" not in g)


class TestSupabaseReleSoAsAlteradas(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = PostgrestFalso()
        self.db = SupabaseDatabase(SupabaseRestClient("https://projeto.supabase.co", "chave", transport=self.srv))

    def test_releitura_pede_so_os_ids_alterados(self) -> None:
        ciclo = PautasDoCiclo(self.db)
        self.srv.tabelas["pautas"].append(
            {"id_pauta": "P3", "titulo_jornalistico": "C", "data_publicacao": "2026-12-04", "pontuacao_editorial": 80}
        )
        self.srv.tabelas["pautas"][0]["titulo_jornalistico"] = "A atualizada"
        ciclo.marcar_alteradas(["P3", "P1"])
        lista = ciclo.atualizar()
        self.assertEqual(self.srv.leituras_completas(), 1)
        self.assertEqual(lista, self.db.get_all_pautas())
        self.assertEqual([p["id_pauta"] for p in lista], ["P3", "P2", "P1"])
        self.assertEqual(lista[2]["titulo_jornalistico"], "A atualizada")
        self.assertTrue(lista[1]["arquivada"])

    def test_get_pautas_por_ids_vazio_nao_vai_ao_banco(self) -> None:
        self.assertEqual(self.db.get_pautas_por_ids([]), [])
        self.assertEqual(self.srv.gets, [])


if __name__ == "__main__":
    unittest.main()
