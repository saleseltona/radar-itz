"""Espelho local de pautas e pendências: baixa a tabela uma vez e depois só o que mudou.
Hermético: PostgREST falso com filtro por data, contagem e paginação, sem rede."""
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from src.espelho_tabelas import EspelhoTabela, params_atendidos
from src.supabase_store import CacheTabelas, SupabaseDatabase, SupabaseRestClient

BASE = "https://projeto.supabase.co"
T0 = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


class PostgrestFalso:
    """Guarda linhas por tabela; o gatilho `atualizado_em` é imitado a cada gravação."""

    def __init__(self, com_marca: bool = True) -> None:
        self.com_marca = com_marca
        self.agora = T0
        self.tabelas: Dict[str, Dict[str, dict]] = {"pautas": {}, "pendencias_apuracao": {}}
        self.gets: List[Tuple[str, Dict[str, str], Optional[str]]] = []
        self.bytes_enviados = 0

    # --- dados de teste
    def gravar(self, tabela: str, linha: dict) -> None:
        linha = dict(linha)
        if self.com_marca:
            linha["atualizado_em"] = self.agora.isoformat()
        self.tabelas[tabela][linha["id_pauta"]] = linha

    def apagar(self, tabela: str, chave: str) -> None:
        del self.tabelas[tabela][chave]

    def passar(self, segundos: float) -> None:
        self.agora += timedelta(seconds=segundos)

    # --- transporte
    def __call__(self, method, url, headers, body, timeout):
        partes = urllib.parse.urlparse(url)
        tabela = partes.path.rsplit("/", 1)[-1]
        params = dict(urllib.parse.parse_qsl(partes.query))
        if method != "GET":
            if method == "POST" and body:
                for linha in json.loads(body):
                    self.gravar(tabela, linha)
            return 201, {}, b""
        self.gets.append((tabela, params, headers.get("Range")))
        linhas = list(self.tabelas.get(tabela, {}).values())
        filtro = params.get("atualizado_em")
        if filtro is not None:
            if not self.com_marca:
                return 400, {}, b'{"message":"column pautas.atualizado_em does not exist"}'
            desde = datetime.fromisoformat(filtro[len("gte."):])
            linhas = [r for r in linhas if datetime.fromisoformat(r["atualizado_em"]) >= desde]
        ordem = params.get("order", "")
        if ordem.startswith("atualizado_em"):
            linhas.sort(key=lambda r: (r["atualizado_em"], r["id_pauta"]))
        else:
            linhas.sort(key=lambda r: r["id_pauta"])
        if params.get("select") and params["select"] != "*":
            cols = params["select"].split(",")
            linhas = [{c: r.get(c) for c in cols} for r in linhas]
        if headers.get("Prefer") == "count=exact":
            return 200, {"Content-Range": f"0-0/{len(linhas)}"}, b"[]"
        faixa = headers.get("Range")
        if faixa:
            ini, fim = (int(x) for x in faixa.split("-"))
            linhas = linhas[ini : fim + 1]
        dados = json.dumps(linhas).encode()
        self.bytes_enviados += len(dados)
        return 200, {}, dados

    def leituras_completas(self, tabela: str) -> int:
        """Leituras da tabela inteira (sem filtro de data nem só a chave), contadas por página 0."""
        return sum(
            1
            for t, p, r in self.gets
            if t == tabela and "atualizado_em" not in p and p.get("select") in (None, "*") and r == "0-999"
        )


class Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def pauta(i: int, titulo: str = "") -> dict:
    return {"id_pauta": f"P{i:04d}", "titulo_jornalistico": titulo or f"Pauta {i}", "texto": "x" * 200}


class TestEspelhoTabela(unittest.TestCase):
    def setUp(self) -> None:
        self.pasta = tempfile.mkdtemp()
        self.banco = PostgrestFalso()
        for i in range(1500):  # mais de uma página de 1000, gravadas ontem, uma a cada 10 s
            self.banco.agora = T0 - timedelta(days=1) + timedelta(seconds=10 * i)
            self.banco.gravar("pautas", pauta(i))
        self.banco.agora = T0
        self.relogio = Relogio()
        self.client = SupabaseRestClient(BASE, "chave", transport=self.banco)

    def espelho(self, **kw) -> EspelhoTabela:
        kw.setdefault("pasta", self.pasta)
        kw.setdefault("margem_s", 300)
        kw.setdefault("recarga_completa_s", 6 * 3600)
        return EspelhoTabela(BASE, "pautas", "id_pauta", relogio=self.relogio, **kw)

    def test_primeira_leitura_baixa_tudo_e_as_seguintes_so_o_que_mudou(self) -> None:
        esp = self.espelho()
        self.assertEqual(len(esp.ler(self.client)), 1500)
        enviados_carga = self.banco.bytes_enviados
        self.banco.passar(1800)
        self.banco.gravar("pautas", pauta(7, "Mudou"))
        self.banco.gravar("pautas", pauta(9999, "Nova"))
        linhas = {r["id_pauta"]: r for r in esp.ler(self.client)}
        self.assertEqual(len(linhas), 1501)
        self.assertEqual(linhas["P0007"]["titulo_jornalistico"], "Mudou")
        self.assertIn("P9999", linhas)
        self.assertEqual(self.banco.leituras_completas("pautas"), 1)
        # A leitura parcial trouxe as 2 linhas novas e as poucas da margem, uma fração da tabela.
        self.assertLess(self.banco.bytes_enviados - enviados_carga, enviados_carga / 20)

    def test_linha_apagada_some_do_espelho(self) -> None:
        esp = self.espelho()
        esp.ler(self.client)
        self.banco.apagar("pautas", "P0003")
        ids = [r["id_pauta"] for r in esp.ler(self.client)]
        self.assertNotIn("P0003", ids)
        self.assertEqual(len(ids), 1499)
        self.assertEqual(self.banco.leituras_completas("pautas"), 1)

    def test_gravacao_dentro_da_margem_nao_se_perde(self) -> None:
        esp = self.espelho()
        esp.ler(self.client)
        self.banco.gravar("pautas", pauta(1, "Agora"))
        esp.ler(self.client)  # a marca passa a ser T0
        # Gravação com hora um pouco anterior à marca (transação mais lenta): a margem a pega.
        self.banco.agora = T0 - timedelta(seconds=60)
        self.banco.gravar("pautas", pauta(3, "Atrasada"))
        linhas = {r["id_pauta"]: r for r in esp.ler(self.client)}
        self.assertEqual(linhas["P0003"]["titulo_jornalistico"], "Atrasada")

    def test_outro_processo_aproveita_o_arquivo(self) -> None:
        self.espelho().ler(self.client)
        self.banco.passar(600)
        self.banco.gravar("pautas", pauta(5, "Do filho"))
        # Processo novo (a varredura nasce vazia): lê o arquivo e baixa só o que mudou.
        outro = self.espelho()
        linhas = {r["id_pauta"]: r for r in outro.ler(self.client)}
        self.assertEqual(linhas["P0005"]["titulo_jornalistico"], "Do filho")
        self.assertEqual(self.banco.leituras_completas("pautas"), 1)
        self.assertEqual(outro.cargas_completas, 0)

    def test_recarga_completa_de_tempos_em_tempos(self) -> None:
        esp = self.espelho()
        esp.ler(self.client)
        self.relogio.t += 6 * 3600
        esp.ler(self.client)
        self.assertEqual(self.banco.leituras_completas("pautas"), 2)

    def test_banco_sem_a_coluna_volta_a_ler_tudo(self) -> None:
        banco = PostgrestFalso(com_marca=False)
        banco.gravar("pautas", pauta(1))
        client = SupabaseRestClient(BASE, "chave", transport=banco)
        esp = EspelhoTabela(BASE, "pautas", "id_pauta", pasta=self.pasta, relogio=self.relogio)
        self.assertEqual(len(esp.ler(client)), 1)
        self.assertTrue(esp.desligado)
        banco.gravar("pautas", pauta(2))
        self.assertEqual(len(esp.ler(client)), 2)

    def test_quem_altera_a_lista_nao_suja_o_espelho(self) -> None:
        esp = self.espelho()
        esp.ler(self.client)[0]["titulo_jornalistico"] = "mexido"
        self.assertNotEqual(esp.ler(self.client)[0]["titulo_jornalistico"], "mexido")


class TestEspelhoNoCliente(unittest.TestCase):
    def setUp(self) -> None:
        self.pasta = tempfile.mkdtemp()
        self.banco = PostgrestFalso()
        for i in range(20):
            self.banco.gravar("pautas", pauta(i))
        espelhos: Dict[tuple, EspelhoTabela] = {}

        def espelho_de(base: str, tabela: str) -> Optional[EspelhoTabela]:
            if tabela != "pautas":
                return None
            return espelhos.setdefault((base, tabela), EspelhoTabela(base, tabela, "id_pauta", pasta=self.pasta))

        self.relogio = Relogio()
        cache = CacheTabelas(ttl=60, relogio=self.relogio)
        self.db = SupabaseDatabase(
            SupabaseRestClient(BASE, "chave", transport=self.banco, cache=cache, espelhos=espelho_de)
        )

    def test_get_all_pautas_usa_o_espelho_e_ve_gravacoes(self) -> None:
        self.assertEqual(len(self.db.get_all_pautas()), 20)
        self.db.client.insert("pautas", [pauta(50, "Nova")])
        ids = [p["id_pauta"] for p in self.db.get_all_pautas()]
        self.assertIn("P0050", ids)
        self.relogio.t += 61
        self.db.get_all_pautas()
        self.assertEqual(self.banco.leituras_completas("pautas"), 1)

    def test_leitura_com_filtro_nao_passa_pelo_espelho(self) -> None:
        self.db.client.select("pautas", params={"id_pauta": "eq.P0001"})
        self.assertEqual(self.banco.gets[-1][1].get("id_pauta"), "eq.P0001")

    def test_params_atendidos(self) -> None:
        self.assertTrue(params_atendidos("pautas", None))
        self.assertTrue(params_atendidos("pautas", {"select": "*"}))
        self.assertTrue(params_atendidos("pendencias_apuracao", {"order": "id_pauta.asc"}))
        self.assertFalse(params_atendidos("pautas", {"order": "data_publicacao.desc"}))
        self.assertFalse(params_atendidos("pautas", {"select": "id_pauta,titulo_jornalistico"}))
        self.assertFalse(params_atendidos("fontes", None))


if __name__ == "__main__":
    unittest.main()
