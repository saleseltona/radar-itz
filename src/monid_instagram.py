"""
Leitura das publicações públicas do Instagram pelo Monid, sem a API da Meta.

Usa a leitura gratuita `sft /free/instagram/posts` (50 por hora e 200 por dia na conta do Monid).
Liga quando existe MONID_API_KEY; sem a chave, a coleta segue pela Graph API.

É uma leitura não oficial: pode parar de funcionar. Cada leitura leva cerca de um minuto, então
todas são pedidas de uma vez e depois consultadas até terminar ou até o prazo.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Union

URL_BASE = "https://api.monid.ai"
PROVEDOR = "sft"
ROTA = "/free/instagram/posts"
METODO = "Monid (leitura pública)"
POSTS_POR_PERFIL = 12
INTERVALO_MINIMO_HORAS = 2.0
LEITURAS_POR_DIA = 195  # o limite é 200; a folga cobre uma varredura manual
FOLGA_MINUTOS = 3
PRAZO_SEGUNDOS = 240
ESPERA_SEGUNDOS = 8

_TERMINAIS = {"COMPLETED", "FAILED", "BLOCKED", "STOPPED", "TIMED_OUT"}
_DICAS = {
    401: "chave recusada; confira MONID_API_KEY no Render",
    402: "sem saldo no Monid",
    403: "chave sem permissão no Monid",
    429: "limite grátis de leituras atingido; volta sozinho mais tarde",
}

ChamarFn = Callable[..., Dict[str, Any]]


class MonidError(Exception):
    """Falha na leitura. afeta_todos=True quando é da conta (chave, saldo ou limite)."""

    def __init__(self, mensagem: str, afeta_todos: bool = False) -> None:
        super().__init__(mensagem)
        self.afeta_todos = afeta_todos


Resultado = Union[List[Dict[str, Any]], MonidError]


def chave() -> str:
    return os.environ.get("MONID_API_KEY", "").strip()


def intervalo_horas(perfis: int) -> float:
    """De quanto em quanto tempo ler cada perfil sem passar do limite diário."""
    return max(INTERVALO_MINIMO_HORAS, perfis * 24 / LEITURAS_POR_DIA)


def esta_na_hora(fonte: Optional[Dict[str, Any]], perfis: int, agora: Optional[datetime] = None) -> bool:
    """False se o Monid já tentou este perfil dentro do intervalo."""
    if not fonte or fonte.get("metodo_acesso") != METODO:
        return True
    try:
        ultima = datetime.fromisoformat(str(fonte.get("ultima_consulta") or ""))
    except ValueError:
        return True
    espera = timedelta(hours=intervalo_horas(perfis), minutes=-FOLGA_MINUTOS)
    return (agora or datetime.now()) - ultima >= espera


def _chamar(metodo: str, caminho: str, chave_api: str, corpo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    req = urllib.request.Request(
        URL_BASE + caminho,
        data=json.dumps(corpo).encode("utf-8") if corpo is not None else None,
        method=metodo,
        headers={
            "Authorization": f"Bearer {chave_api}",
            "Content-Type": "application/json",
            "User-Agent": "RadarItz/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - endereço fixo
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        dica = _DICAS.get(exc.code)
        raise MonidError(f"HTTP {exc.code} no Monid" + (f": {dica}" if dica else ""), exc.code in _DICAS) from exc
    except Exception as exc:  # rede, JSON inválido
        raise MonidError(f"Falha de rede no Monid: {exc}") from exc


def _midia(post: Dict[str, Any]) -> Dict[str, Any]:
    """Publicação do Monid no formato da Graph API, que a coleta já entende."""
    url = str(post.get("url") or "")
    if post.get("mediaType") == "video":
        # A Meta devolvia vídeo como /reel/; o mesmo endereço evita repetir pauta já coletada.
        url = url.replace("instagram.com/p/", "instagram.com/reel/")
    return {
        "permalink": url,
        "caption": post.get("text") or "",
        "timestamp": post.get("postedAt") or "",
        "thumbnail_url": post.get("thumbnailUrl") or "",
    }


def _resultado(run: Dict[str, Any]) -> Resultado:
    status = run.get("status")
    http = (run.get("providerResponse") or {}).get("httpStatus")
    if status == "BLOCKED":
        return MonidError("Monid bloqueou a leitura (saldo ou limite da conta)", afeta_todos=True)
    if http == 404:
        return MonidError("perfil privado, apagado ou não encontrado")
    posts = (run.get("output") or {}).get("posts") if isinstance(run.get("output"), dict) else None
    if status != "COMPLETED" or http != 200 or not isinstance(posts, list):
        return MonidError(f"leitura não concluída no Monid ({status}, HTTP {http})")
    return [_midia(p) for p in posts]


def ler_perfis(
    perfis: List[str],
    chave_api: str,
    chamar: ChamarFn = _chamar,
    dormir: Callable[[float], None] = time.sleep,
    relogio: Callable[[], float] = time.monotonic,
) -> Dict[str, Resultado]:
    """Publicações recentes de cada perfil, ou o erro daquele perfil. Nunca lança."""
    saida: Dict[str, Resultado] = {}
    pendentes: Dict[str, str] = {}
    fim = relogio() + PRAZO_SEGUNDOS
    erro_geral: Optional[MonidError] = None
    for perfil in perfis:
        if erro_geral is not None:
            saida[perfil] = erro_geral
            continue
        corpo = {"provider": PROVEDOR, "endpoint": ROTA,
                 "input": {"body": {"handle": perfil, "limit": POSTS_POR_PERFIL}}}
        try:
            run = chamar("POST", "/v1/run", chave_api, corpo)
        except MonidError as exc:
            saida[perfil] = exc
            if exc.afeta_todos:
                erro_geral = exc
            continue
        if run.get("status") in _TERMINAIS:
            saida[perfil] = _resultado(run)
        elif run.get("runId"):
            pendentes[perfil] = str(run["runId"])
        else:
            saida[perfil] = MonidError("resposta do Monid sem identificação da leitura")

    while pendentes and relogio() < fim:
        dormir(ESPERA_SEGUNDOS)
        for perfil, run_id in list(pendentes.items()):
            try:
                run = chamar("GET", f"/v1/runs/{run_id}", chave_api)
            except MonidError:
                continue  # a leitura segue lá; tenta de novo até o prazo
            if run.get("status") in _TERMINAIS:
                saida[perfil] = _resultado(run)
                del pendentes[perfil]
    for perfil in pendentes:
        saida[perfil] = MonidError("o Monid não respondeu a tempo")
    return saida
