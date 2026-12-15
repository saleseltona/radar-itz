"""
Agrupa no mesmo card as pautas ativas que falam do mesmo fato.

A coleta já funde numa só pauta o que chega com a mesma URL, o mesmo documento ou título muito
parecido e o mesmo tema (src/deduplicator.py). Ainda assim sobram pautas separadas do mesmo fato
(veículos diferentes, temas classificados de outro jeito). A cascata escondia essas repetições
sem dizer nada; no modo "Todas" elas apareciam lado a lado.

Aqui, na leitura (nada é gravado), cada pauta ativa recebe:
- `grupo_fato`: o id da pauta que lidera o grupo (só quando o grupo tem 2 ou mais);
- `grupo_tamanho`: quantas pautas o grupo tem.

Mesmo fato = datas a no máximo 7 dias uma da outra e um destes:
- o critério da cascata (`_mesmo_fato_assinado`: URL, URL complementar, documento oficial ou
  título com similaridade de caracteres >= 0,72);
- títulos com as mesmas palavras de conteúdo: pelo menos 3 em comum e 70% das palavras do título
  menor (sem acento, 4+ letras, sem palavras genéricas como "Imperatriz", "prefeitura", "anuncia").
  Pega "Mecânico morre prensado por micro-ônibus em Açailândia" e "Vídeo: mecânico morre durante
  manutenção em micro-ônibus em Açailândia", que o critério de caracteres não juntava.
Só são comparados os pares que têm alguma palavra rara, URL ou documento em comum (índice
invertido), então o custo fica perto de linear. Medido em 15/12/2026 com as 341 pautas ativas:
~2.700 pares comparados em milissegundos.
A líder é a de maior nota; no empate, a mais recente.

Decisão da redação, gravada em `pautas.id_pauta_relacionada` (coluna que já existia sem uso):
- igual ao próprio id: "separada", nunca entra num grupo;
- id de outra pauta: entra no grupo dela mesmo sem parecer igual.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from src.feed_cascata import _assinatura, _mesmo_fato_assinado, _parse_dt

JANELA_MESMO_FATO = timedelta(days=7)
SEPARADA = "separada"
SOBREPOSICAO_MINIMA = 0.7
PALAVRAS_EM_COMUM_MINIMO = 3
# Palavra que aparece em mais títulos que isso não serve para achar candidatos (só para pontuar).
POSTAGEM_MAXIMA = 40

_GENERICAS = set(
    """a o e de da do das dos em no na nos nas para por com sem que se ao aos as os um uma uns umas
    e foi ser sao mais menos sobre entre apos ate pelo pela pelos pelas seu sua seus suas este esta
    isso esse essa como quando onde nesta neste nessa nesse dia dias ano anos hoje ontem amanha
    imperatriz maranhao cidade municipio municipal prefeitura governo estado nova novo novas novos
    tem vai sera podem pode diz anuncia video videos""".split()
)


def _sem_acento(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def palavras_conteudo(titulo: Any) -> Set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", _sem_acento(str(titulo or ""))) if len(w) >= 4 and w not in _GENERICAS}


def _mesmas_palavras(a: Set[str], b: Set[str]) -> bool:
    if not a or not b:
        return False
    comuns = len(a & b)
    return comuns >= PALAVRAS_EM_COMUM_MINIMO and comuns / min(len(a), len(b)) >= SOBREPOSICAO_MINIMA


def _candidatos(pautas: List[Dict[str, Any]], palavras: List[Set[str]], assin: List[Dict[str, Any]]) -> Set[Tuple[int, int]]:
    """Pares que dividem palavra rara, URL ou documento: só eles podem ser o mesmo fato."""
    indice: Dict[str, List[int]] = defaultdict(list)
    for i, ws in enumerate(palavras):
        for w in ws:
            indice["p:" + w].append(i)
        a = assin[i]
        for u in {a["url"], *a["comp"]} - {""}:
            indice["u:" + u].append(i)
        for d in a["docs"]:
            indice["d:" + d].append(i)
    pares: Set[Tuple[int, int]] = set()
    for chave, lista in indice.items():
        if chave.startswith("p:") and len(lista) > POSTAGEM_MAXIMA:
            continue
        for x in range(len(lista)):
            for y in range(x + 1, len(lista)):
                i, j = lista[x], lista[y]
                if i != j:
                    pares.add((min(i, j), max(i, j)))
    return pares


def _id(p: Dict[str, Any]) -> str:
    return str(p.get("id_pauta") or p.get("id") or "")


def _momento(p: Dict[str, Any]) -> Optional[datetime]:
    return _parse_dt(p.get("data_publicacao")) or _parse_dt(p.get("data_hora_coleta"))


def _nota(p: Dict[str, Any]) -> float:
    try:
        return float(p.get("pontuacao_editorial") or 0)
    except (TypeError, ValueError):
        return 0.0


def marcacao(p: Dict[str, Any]) -> str:
    """'separada', o id de outra pauta (junta manual) ou '' (automático)."""
    rel = str(p.get("id_pauta_relacionada") or "").strip()
    if not rel:
        return ""
    return SEPARADA if rel == _id(p) else rel


def agrupar(pautas: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """id_pauta -> {grupo_fato, grupo_tamanho} para as pautas que estão num grupo com 2+."""
    ids = [_id(p) for p in pautas]
    pos = {pid: i for i, pid in enumerate(ids) if pid}
    pai = list(range(len(pautas)))

    def raiz(i: int) -> int:
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    def unir(i: int, j: int) -> None:
        ri, rj = raiz(i), raiz(j)
        if ri != rj:
            pai[rj] = ri

    marcas = [marcacao(p) for p in pautas]
    assin = [_assinatura(p) for p in pautas]
    momentos = [_momento(p) for p in pautas]

    # Junta manual primeiro.
    for i, m in enumerate(marcas):
        if m and m != SEPARADA and m in pos:
            unir(pos[m], i)

    palavras = [palavras_conteudo(p.get("titulo_jornalistico")) for p in pautas]
    for i, j in sorted(_candidatos(pautas, palavras, assin)):
        if marcas[i] == SEPARADA or marcas[j] == SEPARADA or not ids[i] or not ids[j]:
            continue
        mi, mj = momentos[i], momentos[j]
        if mi and mj and abs(mi - mj) > JANELA_MESMO_FATO:
            continue
        if raiz(i) == raiz(j):
            continue
        if _mesmas_palavras(palavras[i], palavras[j]) or _mesmo_fato_assinado(assin[i], assin[j]):
            unir(i, j)

    grupos: Dict[int, List[int]] = {}
    for i in range(len(pautas)):
        if ids[i]:
            grupos.setdefault(raiz(i), []).append(i)

    saida: Dict[str, Dict[str, Any]] = {}
    for membros in grupos.values():
        if len(membros) < 2:
            continue
        lider = max(
            membros,
            key=lambda k: (_nota(pautas[k]), (momentos[k] or datetime.min).timestamp() if momentos[k] else 0),
        )
        for k in membros:
            saida[ids[k]] = {"grupo_fato": ids[lider], "grupo_tamanho": len(membros)}
    return saida


def aplicar(pautas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Grava `grupo_fato`/`grupo_tamanho` nas pautas (cópias rasas já feitas pela rota)."""
    grupos = agrupar(pautas)
    for p in pautas:
        g = grupos.get(_id(p))
        if g:
            p.update(g)
        p["separada"] = marcacao(p) == SEPARADA
    return pautas
