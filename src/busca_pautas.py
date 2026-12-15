"""
Busca de verdade nas pautas: ativas e arquivadas, texto inteiro, sem depender de acento.

Antes a caixa de busca só filtrava os cards já carregados (ativas, no período e na cascata
escolhidos) e comparava o texto com acento e caixa exatos de uma frase inteira.

Aqui:
- cada termo da consulta precisa aparecer (E lógico); "entre aspas" busca a frase exata;
- acento e maiúsculas não importam ("licitacao" acha "Licitação");
- procura em título, resumo, descrição, ângulo, locais, município, tema, fonte principal e
  complementares e documentos citados;
- ordena por onde achou (título vale mais) e depois pela data mais recente;
- devolve também as arquivadas, marcadas, e um trecho com o termo.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Tuple

# Campo -> peso na ordenação.
CAMPOS_BUSCA: Tuple[Tuple[str, int], ...] = (
    ("titulo_jornalistico", 6),
    ("resumo_3_linhas", 3),
    ("identificadores_documentos", 3),
    ("bairros_locais_instituicoes", 2),
    ("municipio", 2),
    ("tema_especifico", 2),
    ("fonte_principal", 2),
    ("fontes_complementares", 1),
    ("angulo_jornalistico", 1),
    ("descricao_detalhada", 1),
)
CAMPOS_TRECHO = ("descricao_detalhada", "resumo_3_linhas", "angulo_jornalistico", "titulo_jornalistico")
LIMITE_PADRAO = 30
LIMITE_MAXIMO = 100


def sem_acento(texto: Any) -> str:
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def termos_da_consulta(q: str) -> List[str]:
    """Frases entre aspas inteiras; o resto palavra por palavra (2+ letras)."""
    q = sem_acento(q)[:200]
    frases = [f.strip() for f in re.findall(r'"([^"]+)"', q) if f.strip()]
    resto = re.sub(r'"[^"]*"', " ", q)
    palavras = [w for w in re.findall(r"[\w$%.,/-]+", resto) if len(w.strip(".,-/")) >= 2]
    return frases + [w.strip(".,") for w in palavras]


def _trecho(p: Dict[str, Any], termos: List[str], tamanho: int = 180) -> str:
    for campo in CAMPOS_TRECHO:
        original = str(p.get(campo) or "")
        if not original:
            continue
        base = sem_acento(original)
        # sem_acento preserva o tamanho em quase todos os casos (só tira marcas combinantes).
        if len(base) != len(original):
            base = base[: len(original)]
        for t in termos:
            i = base.find(t)
            if i >= 0:
                ini = max(0, i - tamanho // 3)
                fim = min(len(original), ini + tamanho)
                return ("…" if ini > 0 else "") + original[ini:fim].strip() + ("…" if fim < len(original) else "")
    return str(p.get("resumo_3_linhas") or "")[:tamanho]


def buscar(pautas: List[Dict[str, Any]], q: str, limite: int = LIMITE_PADRAO) -> Dict[str, Any]:
    termos = termos_da_consulta(q)
    if not termos:
        return {"q": q, "termos": [], "total": 0, "itens": []}
    achadas: List[Tuple[int, str, Dict[str, Any]]] = []
    for p in pautas:
        textos = {campo: sem_acento(p.get(campo)) for campo, _ in CAMPOS_BUSCA}
        pontos = 0
        for t in termos:
            achou = [peso for campo, peso in CAMPOS_BUSCA if t in textos[campo]]
            if not achou:
                break
            pontos += max(achou) + len(achou) - 1
        else:
            data = str(p.get("data_publicacao") or p.get("data_hora_coleta") or "")
            achadas.append((pontos, data, p))
    # Mesma pontuação: a mais recente primeiro.
    achadas.sort(key=lambda x: x[1], reverse=True)
    achadas.sort(key=lambda x: x[0], reverse=True)
    limite = max(1, min(LIMITE_MAXIMO, int(limite or LIMITE_PADRAO)))
    itens = []
    for pontos, _, p in achadas[:limite]:
        item = dict(p)
        item["busca_trecho"] = _trecho(p, termos)
        item["busca_pontos"] = pontos
        itens.append(item)
    return {"q": q, "termos": termos, "total": len(achadas), "itens": itens}
