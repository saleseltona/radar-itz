"""
Classificação geográfica das pautas em camadas, para o feed em cascata.

Camadas, nesta ordem:
1. Município: nomes e variantes de `data/municipios_niveis.csv` no título (primeiro) e no texto.
2. Palavras-chave por nível (`PALAVRAS_CHAVE_NIVEL` em config.py) quando nenhum município aparece.
3. Fonte (`FONTES_NIVEL`): domínio ou nome do veículo.

Em caso de dúvida a pauta fica como "A_CONFIRMAR" (escopo a confirmar) e não conta para o
mínimo do feed. A nota editorial de 0 a 100 não é alterada aqui.
"""
from __future__ import annotations

import csv
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from src.config import (
    CRITERIOS_N4,
    FONTES_NIVEL,
    MUNICIPIOS_NIVEIS_CSV_PATH,
    N4_MINIMO_CRITERIOS,
    NIVEIS_GEOGRAFICOS,
    NIVEL_A_CONFIRMAR,
    PALAVRAS_CHAVE_NIVEL,
    ROTULOS_NIVEL,
    TERMOS_FALSO_POSITIVO_GEO,
    TERMOS_LIGACAO_LOCAL,
)

logger = logging.getLogger("radar_imperatriz.geo")

NIVEIS_VALIDOS = set(NIVEIS_GEOGRAFICOS) | {NIVEL_A_CONFIRMAR}
CAMPO_POR_QUE_IMPORTA = "por_que_importa_para_imperatriz"


def normalizar(texto: Any) -> str:
    """Minúsculas, sem acento e com espaços simples (para comparar termos)."""
    s = unicodedata.normalize("NFKD", str(texto or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip()


def _contem(texto_norm: str, termo_norm: str) -> bool:
    """Termo inteiro (não pedaço de palavra) dentro do texto normalizado."""
    if not termo_norm:
        return False
    padrao = r"(?<![\w])" + re.escape(termo_norm) + r"(?![\w])"
    return re.search(padrao, texto_norm) is not None


def _ordem(nivel: str) -> int:
    if nivel in NIVEIS_GEOGRAFICOS:
        return NIVEIS_GEOGRAFICOS.index(nivel)
    return len(NIVEIS_GEOGRAFICOS)


@lru_cache(maxsize=4)
def _carregar_municipios_cache(caminho: str, _mtime: float) -> Tuple[Tuple[str, str, Tuple[str, ...]], ...]:
    linhas: List[Tuple[str, str, Tuple[str, ...]]] = []
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            nome = (row.get("municipio") or "").strip()
            nivel = (row.get("nivel") or "").strip()
            if not nome or nivel not in NIVEIS_GEOGRAFICOS:
                if nome:
                    logger.warning("municipios_niveis.csv: nível inválido '%s' para %s (ignorado)", nivel, nome)
                continue
            variantes = {normalizar(nome)}
            for v in (row.get("variantes") or "").split("|"):
                if v.strip():
                    variantes.add(normalizar(v))
            # Nomes comuns (ex.: Estreito, Raposa) só valem pelas variantes explícitas do CSV.
            if normalizar(row.get("nome_sozinho_vale") or "sim") in ("nao", "n", "0", "false"):
                variantes.discard(normalizar(nome))
            linhas.append((nome, nivel, tuple(sorted(variantes, key=len, reverse=True))))
    return tuple(linhas)


def carregar_municipios(caminho: Optional[Path] = None) -> Tuple[Tuple[str, str, Tuple[str, ...]], ...]:
    """Lê o CSV editável de municípios (município, nível, variantes). Recarrega se o arquivo mudar."""
    alvo = Path(caminho or MUNICIPIOS_NIVEIS_CSV_PATH)
    try:
        mtime = alvo.stat().st_mtime
    except OSError:
        logger.warning("Lista de municípios não encontrada em %s", alvo)
        return tuple()
    return _carregar_municipios_cache(str(alvo), mtime)


def _limpar_falsos_positivos(texto_norm: str, fonte_norm: str = "") -> str:
    for termo in TERMOS_FALSO_POSITIVO_GEO:
        texto_norm = texto_norm.replace(normalizar(termo), " ")
    if fonte_norm and len(fonte_norm) >= 4:
        texto_norm = texto_norm.replace(fonte_norm, " ")
    return re.sub(r"\s+", " ", texto_norm).strip()


def _municipios_citados(texto_norm: str, municipios) -> List[Tuple[str, str]]:
    achados: List[Tuple[str, str]] = []
    for nome, nivel, variantes in municipios:
        if any(_contem(texto_norm, v) for v in variantes):
            achados.append((nome, nivel))
    return achados


MUNICIPIO_DA_PALAVRA_CHAVE = {"N1": "Imperatriz", "N2a": "Região Tocantina", "N3": "Maranhão", "N4": "Brasil"}


def _palavra_chave(texto_norm: str, niveis) -> Optional[Tuple[str, str]]:
    for nivel in niveis:
        for p in PALAVRAS_CHAVE_NIVEL.get(nivel, ()):
            if _contem(texto_norm, normalizar(p)):
                return nivel, p
    return None


def _mais_proximo(achados: List[Tuple[str, str]]) -> Tuple[str, str]:
    return min(achados, key=lambda a: _ordem(a[1]))


def _host(url: str) -> str:
    try:
        return (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""


def _camada_fonte(url: str, fonte_nome: str) -> Optional[Dict[str, Any]]:
    host = _host(url)
    nome_norm = normalizar(fonte_nome)
    for regra in FONTES_NIVEL:
        dom = regra.get("dominio")
        if dom and host and (host == dom or host.endswith("." + dom)):
            return regra
        nome = regra.get("nome")
        if nome and nome_norm and _contem(nome_norm, normalizar(nome)):
            return regra
    return None


def _textos(item: Dict[str, Any]) -> Tuple[str, str, str, str]:
    titulo = item.get("titulo_jornalistico") or item.get("titulo") or ""
    corpo = " ".join(
        str(item.get(k) or "")
        for k in ("resumo_3_linhas", "conteudo_integral", "descricao_detalhada")
    )
    url = item.get("url_original") or item.get("url") or ""
    fonte = item.get("fonte_principal") or item.get("fonte_nome") or ""
    return titulo, corpo, url, fonte


def tem_ligacao_local(item: Dict[str, Any]) -> bool:
    """Pauta de fora de Imperatriz que cita a cidade ou algo concreto da região."""
    titulo, corpo, _url, fonte = _textos(item)
    texto = _limpar_falsos_positivos(normalizar(f"{titulo} {corpo}"), normalizar(fonte))
    return any(_contem(texto, normalizar(t)) for t in TERMOS_LIGACAO_LOCAL)


def avaliar_n4(item: Dict[str, Any]) -> Dict[str, Any]:
    """Critérios objetivos do nível nacional e o texto de por que importa para Imperatriz."""
    titulo, corpo, url, fonte = _textos(item)
    texto = _limpar_falsos_positivos(normalizar(f"{titulo} {corpo}"), normalizar(fonte))
    host = _host(url)
    atendidos: List[str] = []
    explicacoes: List[str] = []
    for chave, crit in CRITERIOS_N4.items():
        if chave == "fonte_oficial_federal":
            ok = bool(host) and (host == "gov.br" or host.endswith(".gov.br")) and not (
                host == "ma.gov.br" or host.endswith(".ma.gov.br")
            )
        else:
            ok = any(_contem(texto, normalizar(t)) for t in crit.get("termos", ()))
        if ok:
            atendidos.append(chave)
            if crit.get("explica"):
                explicacoes.append(crit["explica"])
    informado = str(item.get(CAMPO_POR_QUE_IMPORTA) or "").strip()
    por_que = informado or " ".join(explicacoes)
    motivos_reprovacao: List[str] = []
    if len(atendidos) < N4_MINIMO_CRITERIOS:
        motivos_reprovacao.append(
            f"{len(atendidos)} critério(s) objetivo(s), mínimo {N4_MINIMO_CRITERIOS}"
        )
    if not por_que:
        motivos_reprovacao.append(f"campo obrigatório '{CAMPO_POR_QUE_IMPORTA}' vazio")
    return {
        "criterios": atendidos,
        "criterios_rotulos": [CRITERIOS_N4[c]["rotulo"] for c in atendidos],
        CAMPO_POR_QUE_IMPORTA: por_que,
        "aprovado": not motivos_reprovacao,
        "motivo_reprovacao": "; ".join(motivos_reprovacao),
    }


def classificar(item: Dict[str, Any]) -> Dict[str, Any]:
    """Classifica uma pauta (ou item coletado) num nível geográfico.

    Devolve: nivel_geografico, municipio, camada (municipio|palavra_chave|fonte|incerto),
    motivo_escopo (texto curto), ligacao_local (bool) e, para N4, a avaliação dos critérios.
    """
    titulo, corpo, url, fonte = _textos(item)
    fonte_norm = normalizar(fonte)
    t_norm = _limpar_falsos_positivos(normalizar(titulo), fonte_norm)
    c_norm = _limpar_falsos_positivos(normalizar(corpo), fonte_norm)
    municipios = carregar_municipios()

    resultado: Dict[str, Any] = {
        "nivel_geografico": NIVEL_A_CONFIRMAR,
        "municipio": "",
        "camada": "incerto",
        "motivo_escopo": "",
    }

    # O título manda. Ordem: município no título; palavra-chave de Imperatriz, região ou estado no
    # título; município no corpo; qualquer palavra-chave (inclusive nacional) no texto todo.
    achados_titulo = _municipios_citados(t_norm, municipios)
    chave_titulo = _palavra_chave(t_norm, NIVEIS_GEOGRAFICOS[:-1])
    termo_no_titulo = False
    achados_corpo = [] if (achados_titulo or chave_titulo) else _municipios_citados(c_norm, municipios)
    if achados_titulo or achados_corpo:
        nome, nivel = _mais_proximo(achados_titulo or achados_corpo)
        resultado.update(
            nivel_geografico=nivel,
            municipio=nome,
            camada="municipio",
            motivo_escopo=f"Cita {nome}" + (" no título" if achados_titulo else " no texto"),
        )
    else:
        # Camada 2: palavras-chave do nível (o nível mais próximo encontrado vence).
        achado = chave_titulo or _palavra_chave(f"{t_norm} {c_norm}", NIVEIS_GEOGRAFICOS)
        if achado:
            nivel, termo = achado
            termo_no_titulo = _contem(t_norm, normalizar(termo))
            resultado.update(
                nivel_geografico=nivel,
                municipio=MUNICIPIO_DA_PALAVRA_CHAVE.get(nivel, ""),
                camada="palavra_chave",
                motivo_escopo=f"Palavra-chave '{termo}'" + (" no título" if termo_no_titulo else ""),
            )
        # Camada 3: fonte. Confirma a palavra-chave ou decide sozinha quando é fonte confiável.
        regra = _camada_fonte(url, fonte)
        if resultado["camada"] == "incerto":
            if regra and regra.get("confiavel"):
                resultado.update(
                    nivel_geografico=regra["nivel"],
                    municipio=regra.get("municipio", ""),
                    camada="fonte",
                    motivo_escopo=f"Fonte {regra.get('dominio') or regra.get('nome')}",
                )
            elif regra:
                resultado["motivo_escopo"] = (
                    f"Só a fonte indica {ROTULOS_NIVEL.get(regra['nivel'], regra['nivel'])}; "
                    "o texto não cita município"
                )
            else:
                resultado["motivo_escopo"] = "Texto não cita município, região nem fonte conhecida"
        elif regra and regra.get("confiavel") and _ordem(regra["nivel"]) != _ordem(resultado["nivel_geografico"]) and not termo_no_titulo:
            # Palavra-chave só no corpo (ex.: "Dia Nacional de...") contra fonte oficial: vale a fonte.
            resultado.update(
                nivel_geografico=regra["nivel"],
                municipio=regra.get("municipio", ""),
                camada="fonte",
                motivo_escopo=f"Fonte {regra.get('dominio') or regra.get('nome')} ({resultado['motivo_escopo']} só no texto)",
            )
        elif regra and regra.get("confiavel") and _ordem(regra["nivel"]) != _ordem(resultado["nivel_geografico"]):
            # Palavra-chave no título e fonte oficial discordam: dúvida, não adivinha.
            resultado["motivo_escopo"] = (
                f"{resultado['motivo_escopo']} indica {ROTULOS_NIVEL[resultado['nivel_geografico']]}, "
                f"mas a fonte oficial é de {ROTULOS_NIVEL.get(regra['nivel'], regra['nivel'])}"
            )
            resultado.update(nivel_geografico=NIVEL_A_CONFIRMAR, municipio="", camada="incerto")

    nivel = resultado["nivel_geografico"]
    resultado["ligacao_local"] = nivel not in ("N1", NIVEL_A_CONFIRMAR) and tem_ligacao_local(item)
    if nivel == "N4":
        resultado["n4"] = avaliar_n4(item)
        resultado[CAMPO_POR_QUE_IMPORTA] = resultado["n4"][CAMPO_POR_QUE_IMPORTA]
    else:
        resultado[CAMPO_POR_QUE_IMPORTA] = str(item.get(CAMPO_POR_QUE_IMPORTA) or "").strip()
    return resultado


_CACHE_GEO: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
_CACHE_GEO_MAX = 5000


def campos_geo_da_pauta(pauta: Dict[str, Any]) -> Dict[str, Any]:
    """Nível já gravado no banco, ou classificado agora para pautas antigas sem o campo."""
    nivel = str(pauta.get("nivel_geografico") or "").strip()
    if nivel not in NIVEIS_VALIDOS:
        chave = (
            str(pauta.get("id_pauta") or ""),
            str(pauta.get("titulo_jornalistico") or ""),
            str(pauta.get("resumo_3_linhas") or "")[:200],
        )
        if chave in _CACHE_GEO:
            return dict(_CACHE_GEO[chave])
        geo = classificar(pauta)
        if len(_CACHE_GEO) >= _CACHE_GEO_MAX:
            _CACHE_GEO.clear()
        _CACHE_GEO[chave] = geo
        return dict(geo)
    geo = {
        "nivel_geografico": nivel,
        "municipio": str(pauta.get("municipio") or ""),
        "camada": "gravada",
        "motivo_escopo": "",
        CAMPO_POR_QUE_IMPORTA: str(pauta.get(CAMPO_POR_QUE_IMPORTA) or ""),
    }
    geo["ligacao_local"] = nivel not in ("N1", NIVEL_A_CONFIRMAR) and tem_ligacao_local(pauta)
    if nivel == "N4":
        geo["n4"] = avaliar_n4(pauta)
        if not geo[CAMPO_POR_QUE_IMPORTA]:
            geo[CAMPO_POR_QUE_IMPORTA] = geo["n4"][CAMPO_POR_QUE_IMPORTA]
    return geo


def rotulo_escopo(nivel: str, municipio: str = "") -> str:
    """Texto do selo de escopo (ex.: 'Região Tocantina · Açailândia')."""
    base = {"N2a": "Região Tocantina"}.get(nivel) or ROTULOS_NIVEL.get(nivel, ROTULOS_NIVEL[NIVEL_A_CONFIRMAR])
    if nivel in ("N2a", "N2b", "N3") and municipio and municipio not in ("Maranhão", "Região Tocantina"):
        return f"{base} · {municipio}"
    return base


def manter_item_da_cascata(item: Dict[str, Any]) -> Tuple[bool, Dict[str, Any], str]:
    """Filtro da coleta para as consultas regionais/estaduais/nacionais.

    Mantém N1 a N3 e N4 aprovado; recusa N4 reprovado e escopo incerto (essas consultas
    não citam Imperatriz, então um item sem lugar definido é ruído).
    """
    geo = classificar(item)
    nivel = geo["nivel_geografico"]
    if nivel == NIVEL_A_CONFIRMAR:
        return False, geo, "escopo geográfico incerto em consulta regional"
    if nivel == "N4" and not geo["n4"]["aprovado"]:
        return False, geo, "N4 reprovado: " + geo["n4"]["motivo_reprovacao"]
    return True, geo, ""


def niveis_ordenados(niveis: Iterable[str]) -> List[str]:
    return sorted(set(niveis), key=_ordem)
