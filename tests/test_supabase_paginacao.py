"""Paginação das leituras inteiras do Supabase (SupabaseRestClient.select com fetch_all).

Hermético: um PostgREST falso que respeita o cabeçalho Range, o limite de linhas do servidor
(max_rows), o parâmetro `order` e devolve Content-Range. Sem `order`, devolve as linhas na
ordem física da tabela, e um PATCH move a linha alterada para o fim, como o Postgres faz
com a nova versão da linha (MVCC). Isso reproduz o que acontece quando a varredura grava
no banco enquanto o painel lê a tabela em mais de uma página.
"""
from __future__ import annotations

import json
import unittest
import urllib.parse
from typing import Callable, Dict, List, Optional

from src.supabase_store import CacheTabelas, SupabaseRestClient


class PostgrestFalso:
    def __init__(self, linhas: List[dict], chave: str = "id", max_rows: Optional[int] = None) -> None:
        self.linhas = [dict(r) for r in linhas]
        self.chave = chave
        self.max_rows = max_rows
        self.gets = 0
        # Chamado depois de cada GET respondido (número do GET, servidor): simula gravação concorrente.
        self.depois_do_get: Optional[Callable[[int, "PostgrestFalso"], None]] = None

    def atualizar(self, valor_chave: str, **campos) -> None:
        for i, r in enumerate(self.linhas):
            if r[self.chave] == valor_chave:
                nova = dict(r, **campos)
                del self.linhas[i]
                self.linhas.append(nova)  # nova versão vai para o fim do heap
                return

    def inserir(self, linha: dict) -> None:
        self.linhas.append(dict(linha))

    def _filtrar(self, params: Dict[str, str]) -> List[dict]:
        rows = list(self.linhas)
        for campo, cond in params.items():
            if campo in ("select", "order", "limit", "offset", "on_conflict"):
                continue
            op, _, val = cond.partition(".")
            if op == "gt":
                rows = [r for r in rows if str(r.get(campo)) > val]
            elif op == "eq":
                rows = [r for r in rows if str(r.get(campo)) == val]
        ordem = params.get("order")
        if ordem:
            for parte in reversed(ordem.split(",")):
                campo, _, direcao = parte.partition(".")
                rows.sort(key=lambda r: str(r.get(campo) or ""), reverse=direcao.startswith("desc"))
        return rows

    def __call__(self, method, url, headers, body, timeout):
        partes = urllib.parse.urlparse(url)
        params = dict(urllib.parse.parse_qsl(partes.query))
        if method != "GET":
            return 204, {}, b""
        self.gets += 1
        rows = self._filtrar(params)
        total = len(rows)
        inicio = int(params.get("offset", 0))
        fim = total - 1
        if "limit" in params:
            fim = min(fim, inicio + int(params["limit"]) - 1)
        intervalo = headers.get("Range")
        if intervalo:
            a, _, b = intervalo.partition("-")
            inicio = int(a)
            if b:
                fim = min(fim, int(b))
        if self.max_rows is not None:
            fim = min(fim, inicio + self.max_rows - 1)
        pagina = rows[inicio : fim + 1]
        cabecalhos = {"Content-Range": f"{inicio}-{inicio + len(pagina) - 1}/{total}" if pagina else f"*/{total}"}
        resposta = (200, cabecalhos, json.dumps(pagina).encode())
        if self.depois_do_get is not None:
            self.depois_do_get(self.gets, self)
        return resposta


def _linhas(n: int) -> List[dict]:
    return [{"id": f"P{i:05d}", "titulo": f"pauta {i}"} for i in range(n)]


def _cliente(servidor: PostgrestFalso, com_cache: bool = False) -> SupabaseRestClient:
    cache = CacheTabelas(ttl=60) if com_cache else None
    return SupabaseRestClient("https://projeto.supabase.co", "chave", transport=servidor, cache=cache)


class TestPaginacaoSupabase(unittest.TestCase):
    def test_servidor_com_limite_menor_que_a_pagina_nao_corta_a_leitura(self) -> None:
        # max_rows do PostgREST abaixo do page_size do cliente: a primeira página vem "curta"
        # e o laço atual entende que acabou. Resultado: leitura incompleta, sem erro nenhum.
        servidor = PostgrestFalso(_linhas(1200), max_rows=500)
        rows = _cliente(servidor).select("pautas")
        self.assertEqual(len(rows), 1200, "leitura parou na primeira página que o servidor limitou")

    def test_linha_alterada_entre_paginas_nao_duplica_nem_some(self) -> None:
        # 1.100 pautas = 2 páginas de 1.000. Entre a 1ª e a 2ª página a varredura (outro processo)
        # atualiza a pauta P00010: a nova versão vai para o fim e todas as seguintes andam uma casa.
        servidor = PostgrestFalso(_linhas(1100))

        def grava(n_get: int, srv: PostgrestFalso) -> None:
            if n_get == 1:
                srv.atualizar("P00010", titulo="pauta 10 atualizada")

        servidor.depois_do_get = grava
        ids = [r["id"] for r in _cliente(servidor).select("pautas")]
        self.assertEqual(len(ids), len(set(ids)), "pauta repetida na leitura paginada")
        self.assertEqual(set(ids), {f"P{i:05d}" for i in range(1100)}, "pauta sumiu da leitura paginada")

    def test_insercao_entre_paginas_nao_esconde_linha_existente(self) -> None:
        # Mesmo com ordem estável por chave, uma linha nova com chave menor empurra as demais.
        servidor = PostgrestFalso(_linhas(1100))

        def grava(n_get: int, srv: PostgrestFalso) -> None:
            if n_get == 1:
                srv.inserir({"id": "P00000a", "titulo": "nova"})

        servidor.depois_do_get = grava
        ids = [r["id"] for r in _cliente(servidor).select("pautas")]
        self.assertEqual(len(ids), len(set(ids)), "pauta repetida na leitura paginada")
        self.assertTrue({f"P{i:05d}" for i in range(1100)} <= set(ids), "pauta existente sumiu")

    def test_leitura_incompleta_nao_vai_para_o_cache(self) -> None:
        # Se a leitura vier cortada pelo servidor, o resultado ruim não pode ficar 60 s no cache.
        servidor = PostgrestFalso(_linhas(1200), max_rows=500)
        cliente = _cliente(servidor, com_cache=True)
        primeira = cliente.select("pautas")
        servidor.max_rows = None
        segunda = cliente.select("pautas")
        self.assertEqual(len(segunda), 1200, f"cache guardou leitura incompleta ({len(primeira)} linhas)")


if __name__ == "__main__":
    unittest.main()
