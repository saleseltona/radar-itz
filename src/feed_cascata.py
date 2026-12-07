"""
Feed de pautas em cascata geográfica.

Regras (configuráveis em src/config.py):
- Pauta válida: nota editorial >= FEED_NOTA_MINIMA (55). A nota de 0 a 100 não é alterada.
- Ordem dos passos: N1 em 24 h, N1 em 72 h, N2a em 24 h, N2a em 72 h, ... N4 em 72 h.
  O primeiro passo (Imperatriz, 24 h) entra inteiro; os seguintes só até atingir FEED_MINIMO_PAUTAS.
- N4 só entra com N4_MINIMO_CRITERIOS critérios objetivos, o campo
  "por_que_importa_para_imperatriz" preenchido e nota >= N4_NOTA_MINIMA.
- Duplicadas entre níveis: fica a do nível mais próximo. Se uma versão do fato foi arquivada,
  nenhuma volta pelo fallback.
- Emergências (até 72 h) sempre no topo, de qualquer nível.
- Escopo a confirmar: aparece no fim, com selo próprio, e não conta para o mínimo.
- Ordenação dentro do feed: nota × FATOR_PROXIMIDADE[nível] + BONUS_LIGACAO_LOCAL (se houver), até 100.
"""
from __future__ import annotations

import difflib
from collections import Counter
from functools import lru_cache
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.config import (
    BONUS_LIGACAO_LOCAL,
    FATOR_PROXIMIDADE,
    FEED_JANELAS_HORAS,
    FEED_MINIMO_PAUTAS,
    FEED_NOTA_MINIMA,
    N4_NOTA_MINIMA,
    NIVEIS_GEOGRAFICOS,
    NIVEL_A_CONFIRMAR,
    ROTULOS_NIVEL,
)
from src.geo_classificador import CAMPO_POR_QUE_IMPORTA, campos_geo_da_pauta, normalizar, rotulo_escopo
from src.database import COLUNAS_GEO_PAUTAS

SIMILARIDADE_DUPLICADA = 0.72


def _nota(p: Dict[str, Any]) -> int:
    try:
        return int(float(p.get("pontuacao_editorial") or 0))
    except (TypeError, ValueError):
        return 0


def _parse_dt(valor: Any) -> Optional[datetime]:
    s = str(valor or "").strip()
    if not s:
        return None
    for fmt, n in (("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%dT%H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(s[:n], fmt)
        except ValueError:
            continue
    return None


def momento_da_pauta(p: Dict[str, Any], agora: datetime) -> Optional[datetime]:
    """Quando a pauta aconteceu/foi publicada, para medir a janela.

    `data_publicacao` costuma vir só com a data. Nesse caso vale a hora da coleta se for o
    mesmo dia; senão, o fim do dia publicado (nunca depois de agora).
    """
    coleta = _parse_dt(p.get("data_hora_coleta"))
    pub_raw = str(p.get("data_publicacao") or "").strip()
    pub = _parse_dt(pub_raw)
    if pub is None:
        return coleta
    if len(pub_raw) <= 10:
        if coleta and coleta.date() == pub.date():
            pub = coleta
        else:
            pub = pub.replace(hour=23, minute=59, second=59)
    return min(pub, agora)


def _emergencia(p: Dict[str, Any]) -> bool:
    return p.get("prioridade") == "Emergência" or str(p.get("emergencia_sinalizada") or "0") not in ("0", "", "False", "false", "None")


def nota_ordenacao(nota: int, nivel: str, ligacao_local: bool) -> int:
    fator = FATOR_PROXIMIDADE.get(nivel, FATOR_PROXIMIDADE.get(NIVEL_A_CONFIRMAR, 0.6))
    bonus = BONUS_LIGACAO_LOCAL if ligacao_local else 0
    return max(0, min(100, int(round(nota * fator + bonus))))


def _ordem_nivel(nivel: str) -> int:
    return NIVEIS_GEOGRAFICOS.index(nivel) if nivel in NIVEIS_GEOGRAFICOS else len(NIVEIS_GEOGRAFICOS)


def _assinatura(p: Dict[str, Any]) -> Dict[str, Any]:
    """Tudo o que a comparação de fatos usa, calculado uma vez por pauta (e não a cada par)."""
    url = str(p.get("url_original") or "").strip().lower()
    comp = {u.strip().lower() for u in str(p.get("urls_complementares") or "").split(";") if u.strip()}
    docs = {d.strip().lower() for d in str(p.get("identificadores_documentos") or "").split(";") if d.strip()}
    titulo = normalizar(p.get("titulo_jornalistico"))
    return {"url": url, "comp": comp, "docs": docs, "titulo": titulo, "letras": Counter(titulo)}


def _mesmo_fato_assinado(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    ua, ub = a["url"], b["url"]
    if ua and ua == ub:
        return True
    if (ua and ua in b["comp"]) or (ub and ub in a["comp"]):
        return True
    if a["docs"] & b["docs"]:
        return True
    ta, tb = a["titulo"], b["titulo"]
    if not ta or not tb:
        return False
    total = len(ta) + len(tb)
    # Limites superiores exatos de SequenceMatcher.ratio(), do mais barato ao mais caro:
    # tamanho (real_quick_ratio) e letras em comum (quick_ratio). Só os pares que passam
    # nos dois pagam o difflib, e o resultado é o mesmo de antes.
    if 2.0 * min(len(ta), len(tb)) / total < SIMILARIDADE_DUPLICADA:
        return False
    comuns = sum((a["letras"] & b["letras"]).values())
    if 2.0 * comuns / total < SIMILARIDADE_DUPLICADA:
        return False
    return _titulos_parecidos(ta, tb)


@lru_cache(maxsize=100_000)
def _titulos_parecidos(ta: str, tb: str) -> bool:
    """Guardado entre pedidos: os títulos não mudam, só chegam pautas novas a comparar."""
    return difflib.SequenceMatcher(None, ta, tb).ratio() >= SIMILARIDADE_DUPLICADA


def _mesmo_fato(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return _mesmo_fato_assinado(_assinatura(a), _assinatura(b))


def _deduplicar(entradas: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Agrupa o mesmo fato em níveis diferentes. Fica o mais próximo; grupo com arquivada sai inteiro."""
    grupos: List[List[Dict[str, Any]]] = []
    assinaturas: List[List[Dict[str, Any]]] = []
    for e in entradas:
        ass = _assinatura(e["pauta"])
        for g, ags in zip(grupos, assinaturas):
            if any(_mesmo_fato_assinado(ass, o) for o in ags):
                g.append(e)
                ags.append(ass)
                break
        else:
            grupos.append([e])
            assinaturas.append([ass])

    mantidas: List[Dict[str, Any]] = []
    removidas: List[Dict[str, Any]] = []
    for g in grupos:
        if any(e["arquivada"] for e in g):
            removidas.extend(e for e in g if not e["arquivada"])
            continue
        g.sort(key=lambda e: (_ordem_nivel(e["nivel"]), -e["nota"], -(e["momento"].timestamp() if e["momento"] else 0)))
        mantidas.append(g[0])
        for e in g[1:]:
            e["duplicada_de"] = g[0]["id"]
            removidas.append(e)
    return mantidas, removidas


def _rotulo_passo(nivel: str, janela: int) -> str:
    return f"{ROTULOS_NIVEL[nivel]} ({janela} h)"


def montar_feed(
    pautas: Iterable[Dict[str, Any]],
    agora: Optional[datetime] = None,
    minimo: Optional[int] = None,
    nota_minima: Optional[int] = None,
    janelas: Optional[Tuple[int, ...]] = None,
) -> Dict[str, Any]:
    """Seleciona e ordena as pautas do feed. `pautas` pode incluir arquivadas (campo `arquivada`):
    elas nunca aparecem, mas impedem que outra versão do mesmo fato volte pelo fallback."""
    agora = agora or datetime.now()
    minimo = FEED_MINIMO_PAUTAS if minimo is None else max(1, int(minimo))
    nota_minima = FEED_NOTA_MINIMA if nota_minima is None else int(nota_minima)
    janelas = tuple(janelas or FEED_JANELAS_HORAS)
    janela_max = max(janelas)
    limite = agora - timedelta(hours=janela_max)

    entradas: List[Dict[str, Any]] = []
    for p in pautas:
        momento = momento_da_pauta(p, agora)
        if momento is None or momento < limite:
            continue
        geo = campos_geo_da_pauta(p)
        nivel = geo["nivel_geografico"]
        nota = _nota(p)
        n4 = geo.get("n4") or {}
        motivo_invalida = ""
        if nota < nota_minima:
            motivo_invalida = f"nota {nota} abaixo de {nota_minima}"
        elif nivel == "N4":
            if not n4.get("aprovado"):
                motivo_invalida = "N4 reprovado: " + (n4.get("motivo_reprovacao") or "critérios insuficientes")
            elif nota < N4_NOTA_MINIMA:
                motivo_invalida = f"N4 reprovado: nota {nota} abaixo de {N4_NOTA_MINIMA}"
        entradas.append(
            {
                "id": str(p.get("id_pauta") or ""),
                "pauta": p,
                "arquivada": bool(p.get("arquivada")) and str(p.get("arquivada")) not in ("0", "False", "false"),
                "nivel": nivel,
                "municipio": geo.get("municipio") or "",
                "camada": geo.get("camada", ""),
                "motivo_escopo": geo.get("motivo_escopo", ""),
                "ligacao_local": bool(geo.get("ligacao_local")),
                "por_que": geo.get(CAMPO_POR_QUE_IMPORTA) or "",
                "criterios_n4": n4.get("criterios_rotulos", []),
                "nota": nota,
                "ordem": nota_ordenacao(nota, nivel, bool(geo.get("ligacao_local"))),
                "momento": momento,
                "horas": max(0.0, (agora - momento).total_seconds() / 3600.0),
                "emergencia": _emergencia(p),
                "motivo_invalida": motivo_invalida,
            }
        )

    mantidas, duplicadas = _deduplicar(entradas)

    def chave(e: Dict[str, Any]):
        return (-e["ordem"], -e["nota"], e["horas"], e["id"])

    escolhidas: List[Dict[str, Any]] = []
    usados: set = set()
    contadas = 0

    def conta(e: Dict[str, Any]) -> bool:
        return not e["motivo_invalida"] and e["nivel"] in NIVEIS_GEOGRAFICOS

    # 1. Emergências no topo, de qualquer nível (sem fallback: entram por serem emergência).
    # O filtro do N4 vale também aqui: emergência nacional sem ligação com Imperatriz não entra.
    emergencias = [
        e for e in mantidas if e["emergencia"] and not e["motivo_invalida"].startswith("N4 reprovado")
    ]
    for e in sorted(emergencias, key=chave):
        e["passo"] = "Emergência"
        e["janela"] = janela_max
        e["motivo_fallback"] = ""
        escolhidas.append(e)
        usados.add(e["id"])
        if conta(e):
            contadas += 1

    # 2. Cascata por nível e janela.
    passos: List[Dict[str, Any]] = []
    validas = [e for e in mantidas if conta(e) and e["id"] not in usados]
    nivel_usado = ""
    janela_usada = 0
    primeiro = True
    validas_n1: Dict[int, int] = {}
    for nivel in NIVEIS_GEOGRAFICOS:
        if not primeiro and contadas >= minimo:
            break
        for janela in janelas:
            if not primeiro and contadas >= minimo:
                break
            pool = sorted(
                (e for e in validas if e["nivel"] == nivel and e["horas"] <= janela and e["id"] not in usados),
                key=chave,
            )
            if nivel == "N1":
                validas_n1[janela] = sum(1 for e in validas if e["nivel"] == "N1" and e["horas"] <= janela)
            adicionadas = 0
            for e in pool:
                if not primeiro and contadas >= minimo:
                    break
                e["passo"] = _rotulo_passo(nivel, janela)
                e["janela"] = janela
                e["motivo_fallback"] = ""
                escolhidas.append(e)
                usados.add(e["id"])
                contadas += 1
                adicionadas += 1
            passos.append({"nivel": nivel, "janela_horas": janela, "adicionadas": adicionadas, "total_apos": contadas})
            if adicionadas:
                nivel_usado, janela_usada = nivel, janela
            primeiro = False

    # Motivo do fallback (o feed só "desce" quando o passo inicial não bastou).
    n1_24 = validas_n1.get(janelas[0], 0)
    fallback_ativo = any(
        p["adicionadas"] and (p["nivel"] != "N1" or p["janela_horas"] != janelas[0]) for p in passos
    )
    motivo_geral = ""
    if fallback_ativo:
        usados_txt = ", ".join(
            _rotulo_passo(p["nivel"], p["janela_horas"])
            for p in passos
            if p["adicionadas"] and (p["nivel"] != "N1" or p["janela_horas"] != janelas[0])
        )
        motivo_geral = (
            f"Imperatriz teve {n1_24} pauta(s) válida(s) (nota ≥ {nota_minima}) nas últimas {janelas[0]} h; "
            f"o mínimo é {minimo}. Completado com: {usados_txt}."
        )
        for e in escolhidas:
            if e.get("passo") not in ("Emergência", _rotulo_passo("N1", janelas[0])):
                e["motivo_fallback"] = (
                    f"Fallback {e['passo']}: Imperatriz teve {n1_24} de {minimo} pautas válidas em {janelas[0]} h."
                )
    if not nivel_usado and escolhidas:
        primeira = escolhidas[0]
        nivel_usado, janela_usada = primeira["nivel"], primeira.get("janela", janela_max)

    # 3. Escopo a confirmar: fica no fim, não conta para o mínimo e não vira fallback.
    a_confirmar = sorted(
        (
            e
            for e in mantidas
            if e["nivel"] == NIVEL_A_CONFIRMAR and e["id"] not in usados and e["nota"] >= nota_minima
        ),
        key=chave,
    )
    for e in a_confirmar:
        e["passo"] = "Escopo a confirmar"
        e["janela"] = janela_max
        e["motivo_fallback"] = ""

    contagem = {n: 0 for n in NIVEIS_GEOGRAFICOS}
    contagem[NIVEL_A_CONFIRMAR] = 0
    for e in escolhidas + a_confirmar:
        contagem[e["nivel"]] = contagem.get(e["nivel"], 0) + 1

    def saida(e: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "id_pauta": e["id"],
            "nivel_geografico": e["nivel"],
            "municipio": e["municipio"],
            "escopo": rotulo_escopo(e["nivel"], e["municipio"]),
            "camada_escopo": e["camada"],
            "motivo_escopo": e["motivo_escopo"],
            "motivo_fallback": e.get("motivo_fallback", ""),
            "passo": e.get("passo", ""),
            "janela_horas": e.get("janela", 0),
            "nota_editorial": e["nota"],
            "nota_ordenacao": e["ordem"],
            "ligacao_local": e["ligacao_local"],
            "emergencia": e["emergencia"],
            "conta_para_minimo": conta(e) and e.get("passo") != "Escopo a confirmar",
            CAMPO_POR_QUE_IMPORTA: e["por_que"],
            "criterios_n4": e["criterios_n4"],
        }

    return {
        "itens": [saida(e) for e in escolhidas + a_confirmar],
        "contagem_por_nivel": contagem,
        "minimo": minimo,
        "nota_minima": nota_minima,
        "janelas_horas": list(janelas),
        "pautas_validas": contadas,
        "atingiu_minimo": contadas >= minimo,
        "fallback_ativo": fallback_ativo,
        "motivo_fallback": motivo_geral,
        "nivel_usado": nivel_usado,
        "janela_usada_horas": janela_usada,
        "passos": passos,
        "duplicadas_removidas": [
            {"id_pauta": e["id"], "nivel_geografico": e["nivel"], "duplicada_de": e.get("duplicada_de", "arquivada")}
            for e in duplicadas
        ],
        "invalidas": [
            {"id_pauta": e["id"], "nivel_geografico": e["nivel"], "motivo": e["motivo_invalida"]}
            for e in mantidas
            if e["motivo_invalida"] and e["id"] not in usados
        ],
        "rotulos_nivel": dict(ROTULOS_NIVEL),
        "gerado_em": agora.isoformat(timespec="seconds"),
    }


def atualizar_motivos_fallback(db: Any, pautas: List[Dict[str, Any]], feed: Dict[str, Any]) -> int:
    """Grava no banco o nível, o município e o motivo do fallback das pautas que mudaram.

    Só escreve o que mudou (poucas gravações por rodada). Devolve quantas pautas foram atualizadas.
    """
    por_id = {str(p.get("id_pauta") or ""): p for p in pautas}
    novos: Dict[str, Dict[str, Any]] = {}
    for item in feed.get("itens", []):
        novos[item["id_pauta"]] = {
            "nivel_geografico": item["nivel_geografico"],
            "municipio": item["municipio"],
            "motivo_fallback": item.get("motivo_fallback", ""),
        }
        if item.get(CAMPO_POR_QUE_IMPORTA):
            novos[item["id_pauta"]][CAMPO_POR_QUE_IMPORTA] = item[CAMPO_POR_QUE_IMPORTA]
    # Quem saiu do feed perde o motivo antigo.
    for pid, p in por_id.items():
        if pid not in novos and str(p.get("motivo_fallback") or ""):
            novos[pid] = {"motivo_fallback": ""}
    feitas = 0
    for pid, campos in novos.items():
        atual = por_id.get(pid)
        if atual is None:
            continue
        mudou = {k: v for k, v in campos.items() if str(atual.get(k) or "") != str(v or "")}
        if mudou:
            db.atualizar_campos_geo(pid, mudou)
            # A lista da varredura segue igual ao banco sem precisar relê-lo (como o banco grava).
            atual.update({k: str(v or "") for k, v in mudou.items() if k in COLUNAS_GEO_PAUTAS})
            feitas += 1
    return feitas
