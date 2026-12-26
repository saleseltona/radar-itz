"""Constantes, caches, limites e utilitários compartilhados pelo servidor e pelas rotas."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.config import BASE_DIR, FIORILLI_DEFAULT_YEARS
# Anos de contratos PNCP lidos para o cruzamento (inclui exercícios anteriores ainda vigentes)
from src.transparencia_cross import PNCP_ANOS_CRUZAMENTO

logger = logging.getLogger("radar_imperatriz.web")

STATIC_DIR = BASE_DIR / "static"

# Política de conteúdo do painel. O HTML ainda tem scripts e onclick embutidos, por isso
# 'unsafe-inline'. O que ela já garante: scripts só deste site, chamadas de rede só para este
# site (um script injetado não consegue mandar o token para fora por fetch), nenhum site pode
# embutir o painel.
PAINEL_CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' https: data: blob:",
        "connect-src 'self'",
        "manifest-src 'self'",
        "worker-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

# Arquivos do app instalável servidos na raiz (o service worker só controla o escopo da sua pasta).
PWA_ARQUIVOS = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
    "/apple-touch-icon.png": ("icons/apple-touch-icon.png", "image/png"),
    "/apple-touch-icon-precomposed.png": ("icons/apple-touch-icon.png", "image/png"),
    "/favicon.ico": ("icons/icon-192.png", "image/png"),
}

# ---------------------------------------------------------------------------
# Cache curto do /api/transparencia/resumo
# ---------------------------------------------------------------------------
# Montar o resumo lê todas as tabelas Fiorilli e os contratos PNCP (15–20 s no Render com
# Supabase). O resultado só muda quando uma sincronização ou retificação grava dados, então
# guardamos a resposta por alguns minutos e a descartamos em qualquer gravação desse tipo.
# RADAR_RESUMO_CACHE_SEGUNDOS=0 desliga.
ROTAS_QUE_MUDAM_TRANSPARENCIA = (
    "/api/pncp/sync",
    "/api/transparencia/sync",
    "/api/pncp/retificar",
    "/api/pncp/ignorar",
    "/api/pncp/tema",
)
TAREFAS_QUE_MUDAM_TRANSPARENCIA = ("pncp", "fiorilli")


def _resumo_cache_ttl() -> float:
    try:
        return max(0.0, float(os.getenv("RADAR_RESUMO_CACHE_SEGUNDOS", "300")))
    except ValueError:
        return 300.0


class CacheResumoTransparencia:
    """Guarda respostas por chave com prazo; uma geração nova invalida tudo, inclusive o que está em cálculo."""

    def __init__(self, relogio: Callable[[], float] = time.monotonic) -> None:
        self.relogio = relogio
        self._lock = threading.Lock()
        self._geracao = 0
        self._itens: Dict[Any, Tuple[float, int, Any]] = {}
        self._travas: Dict[Any, threading.Lock] = {}

    def invalidar(self) -> None:
        with self._lock:
            self._geracao += 1
            self._itens.clear()

    def obter(self, chave: Any, calcular: Callable[[], Any], ttl: float) -> Tuple[Any, bool]:
        """Devolve (valor, veio_do_cache). Pedidos simultâneos da mesma chave calculam uma vez só."""
        if ttl <= 0:
            return calcular(), False
        with self._lock:
            trava = self._travas.setdefault(chave, threading.Lock())
        with trava:
            with self._lock:
                item = self._itens.get(chave)
                if item and item[1] == self._geracao and item[0] > self.relogio():
                    return item[2], True
                geracao = self._geracao
            valor = calcular()
            with self._lock:
                # Se algo gravou dados durante o cálculo, não guarda um resultado possivelmente velho.
                if geracao == self._geracao:
                    self._itens[chave] = (self.relogio() + ttl, geracao, valor)
            return valor, False


CACHE_RESUMO = CacheResumoTransparencia()


class DadosTransparencia:
    """Linhas do PNCP e do Fiorilli usadas pela Transparência, guardadas no mesmo cache do resumo.

    O caro é ler as tabelas (no Supabase, idas e vindas pela rede); calcular o cruzamento sobre
    elas leva décimos de segundo. Guardar as linhas faz resumo, cruzamento, dispensas e exports
    lerem o banco uma vez a cada `RADAR_RESUMO_CACHE_SEGUNDOS`, e as mesmas gravações que
    descartam o resumo descartam estas linhas. Os construtores do cruzamento não alteram as
    linhas recebidas (montam dicionários novos), então elas podem ser compartilhadas.
    """

    def __init__(self, db: Any) -> None:
        self.db = db
        # SQLite: o caminho do arquivo entra na chave (cada banco tem as suas linhas).
        self.origem = (getattr(db, "backend_name", "sqlite"), str(getattr(db, "db_path", "") or ""))

    def _obter(self, nome: str, calcular: Callable[[], Any], *args: Any) -> Any:
        valor, _ = CACHE_RESUMO.obter(("dados",) + self.origem + (nome,) + args, calcular, _resumo_cache_ttl())
        return valor

    @staticmethod
    def _exercicios(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [r for r in rows if int(r.get("ano") or 0) in FIORILLI_DEFAULT_YEARS]

    def pncp_cruzamento(self) -> List[Dict[str, Any]]:
        return self._obter(
            "pncp_cruzamento",
            lambda: self.db.get_effective_pncp_contratos(ano=None, anos=PNCP_ANOS_CRUZAMENTO),
        )

    def pncp_exercicio(self, ano: Optional[int]) -> List[Dict[str, Any]]:
        return self._obter(
            "pncp_exercicio",
            lambda: self.db.get_effective_pncp_contratos(ano=ano, anos=FIORILLI_DEFAULT_YEARS),
            ano,
        )

    def fornecedores(self, ano: Optional[int]) -> List[Dict[str, Any]]:
        return self._obter(
            "fornecedores", lambda: self._exercicios(self.db.get_fiorilli_despesas_fornecedores(ano=ano)), ano
        )

    def contratos(self, ano: Optional[int], somente_diretas: bool = False) -> List[Dict[str, Any]]:
        if somente_diretas:
            carregar = lambda: self._exercicios(self.db.get_fiorilli_contratos(ano=ano, somente_diretas=True))  # noqa: E731
        else:
            carregar = lambda: self._exercicios(self.db.get_fiorilli_contratos(ano=ano))  # noqa: E731
        return self._obter("contratos", carregar, ano, bool(somente_diretas))

    def receitas(self) -> List[Dict[str, Any]]:
        return self._obter("receitas", lambda: self._exercicios(self.db.get_fiorilli_receitas(ano=None)))

    def orgaos(self) -> List[Dict[str, Any]]:
        return self._obter("orgaos", lambda: self._exercicios(self.db.get_fiorilli_despesas_orgaos(ano=None)))

    def meta(self) -> Dict[str, Any]:
        return self._obter("meta", self.db.get_fiorilli_meta)

    def cobertura(self) -> Optional[Dict[str, Any]]:
        return self._obter("cobertura", lambda: pncp_cobertura_registrada(self.db))


# Rotas públicas pesadas (cruzamento, dispensas e exports): chamadas por minuto por IP. Folgado
# para a rolagem do celular (cada página é uma chamada); o cache de linhas já tira o peso do banco.
# Campos das pautas que o painel não mostra: ficam fora de /api/pautas?campos=painel.
CAMPOS_FORA_DO_PAINEL = frozenset({
    "descricao_detalhada",
    "justificativa_pontuacao",
    "detalhes_denuncia_json",
    "titulo_normalizado",
    "motivo_selecao",
    "publico_afetado",
})
LIMITE_MAXIMO_PAGINA = 500


PRIORIDADES_FONTE = ("Alta", "Média", "Baixa")


def _texto_curto(valor: Any, limite: int) -> str:
    """Texto de formulário numa linha só, sem espaços sobrando e com tamanho máximo."""
    return " ".join(str(valor or "").split())[:limite]


def paginar_lista(itens: List[Dict[str, Any]], pagina: Any, limite: Any) -> Dict[str, Any]:
    """Envelope de paginação ({items, total, pagina, limite, total_paginas}) com valores saneados."""
    try:
        limite_val = min(LIMITE_MAXIMO_PAGINA, max(1, int(str(limite))))
    except ValueError:
        limite_val = 50
    total = len(itens)
    total_paginas = max(1, -(-total // limite_val))
    try:
        pagina_val = min(total_paginas, max(1, int(str(pagina))))
    except ValueError:
        pagina_val = 1
    inicio = (pagina_val - 1) * limite_val
    return {
        "items": itens[inicio:inicio + limite_val],
        "total": total,
        "pagina": pagina_val,
        "limite": limite_val,
        "total_paginas": total_paginas,
    }


MAX_PESADAS_POR_IP = 60


def invalidar_cache_transparencia(*_args: Any) -> None:
    CACHE_RESUMO.invalidar()


# Autorização das rotas que gravam dados.
# Com RADAR_ADMIN_TOKEN definido, exige o header X-Radar-Token (ou Authorization: Bearer).
# Sem o token, só aceita acesso local direto (127.0.0.1 / ::1, sem proxy na frente).
ADMIN_TOKEN_ENV = "RADAR_ADMIN_TOKEN"
_LOOPBACK_ADDRESSES = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
_LOOPBACK_HOSTNAMES = {"localhost", "127.0.0.1", "::1"}
_PROXY_HEADERS = (
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "X-Real-IP",
    "Forwarded",
    "X-Vercel-Forwarded-For",
    "CF-Connecting-IP",
)


# Limite contra força bruta no token: 5 tentativas erradas por minuto por IP.
# Durante o bloqueio, nem o token certo é aceito daquele IP (senão o robô continuaria tentando).
MAX_TENTATIVAS_TOKEN = 5
JANELA_TENTATIVAS_S = 60.0
MAX_CORPO_POST = 262_144


class LimiteTentativas:
    """Conta tentativas de token erradas por IP numa janela deslizante (memória do processo).

    O mesmo token errado repetido conta uma vez só: um navegador com token antigo salvo
    não bloqueia o próprio dono, e um robô precisa de palpites diferentes, que são contados.
    """

    def __init__(self, maximo: int = MAX_TENTATIVAS_TOKEN, janela_s: float = JANELA_TENTATIVAS_S,
                 relogio: Callable[[], float] = time.monotonic, max_ips: int = 10_000) -> None:
        self.maximo = maximo
        self.janela_s = janela_s
        self.relogio = relogio
        self.max_ips = max_ips
        self._falhas: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def _limpar(self, ip: str, agora: float) -> deque:
        fila = self._falhas.get(ip)
        if fila is None:
            return deque()
        while fila and agora - fila[0][0] >= self.janela_s:
            fila.popleft()
        if not fila:
            self._falhas.pop(ip, None)
        return fila

    def segundos_bloqueado(self, ip: str) -> int:
        """0 se o IP pode tentar; senão, quantos segundos faltam para liberar."""
        with self._lock:
            agora = self.relogio()
            fila = self._limpar(ip, agora)
            if len(fila) < self.maximo:
                return 0
            return max(1, int(fila[0][0] + self.janela_s - agora + 0.999))

    def registrar_falha(self, ip: str, token: str = "") -> bool:
        """Registra um palpite errado; devolve False se esse mesmo palpite já estava contado."""
        with self._lock:
            agora = self.relogio()
            if ip not in self._falhas and len(self._falhas) >= self.max_ips:
                for antigo in list(self._falhas):
                    self._limpar(antigo, agora)
                if len(self._falhas) >= self.max_ips:
                    self._falhas.pop(next(iter(self._falhas)))
            fila = self._limpar(ip, agora)
            marca = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
            if any(m == marca for _, m in fila):
                return False
            fila.append((agora, marca))
            self._falhas[ip] = fila
            return True


LIMITE_TENTATIVAS_TOKEN = LimiteTentativas()

# Atualização ao abrir sem token (POST /api/auto-atualizar/abrir): limite de chamadas por IP.
MAX_ABRIR_POR_IP = 6
JANELA_ABRIR_S = 60.0


class LimiteChamadas:
    """Janela deslizante de chamadas por IP (memória do processo)."""

    def __init__(self, maximo: int = MAX_ABRIR_POR_IP, janela_s: float = JANELA_ABRIR_S,
                 relogio: Callable[[], float] = time.monotonic, max_ips: int = 10_000) -> None:
        self.maximo = maximo
        self.janela_s = janela_s
        self.relogio = relogio
        self.max_ips = max_ips
        self._chamadas: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def tentar(self, ip: str) -> int:
        """Registra a chamada e devolve 0; se o IP passou do limite, devolve os segundos de espera."""
        with self._lock:
            agora = self.relogio()
            fila = self._chamadas.get(ip)
            if fila is None:
                if len(self._chamadas) >= self.max_ips:
                    for antigo in list(self._chamadas):
                        f = self._chamadas[antigo]
                        while f and agora - f[0] >= self.janela_s:
                            f.popleft()
                        if not f:
                            self._chamadas.pop(antigo, None)
                    if len(self._chamadas) >= self.max_ips:
                        self._chamadas.pop(next(iter(self._chamadas)))
                fila = deque()
                self._chamadas[ip] = fila
            while fila and agora - fila[0] >= self.janela_s:
                fila.popleft()
            if len(fila) >= self.maximo:
                return max(1, int(fila[0] + self.janela_s - agora + 0.999))
            fila.append(agora)
            return 0


LIMITE_ABRIR = LimiteChamadas()
LIMITE_PESADAS = LimiteChamadas(maximo=MAX_PESADAS_POR_IP)


def resolve_static_file(rel_name: str) -> Optional[Path]:
    """Resolve um arquivo dentro de STATIC_DIR, recusando qualquer caminho que saia da pasta."""
    static_root = STATIC_DIR.resolve()
    try:
        candidate = (static_root / rel_name).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    try:
        candidate.relative_to(static_root)
    except ValueError:
        return None
    try:
        return candidate if candidate.is_file() else None
    except (OSError, ValueError):
        return None


def parse_brl_number(raw: Any) -> Optional[float]:
    """Converte valor monetário PT-BR ('R$ 1.682.632,75') ou decimal ('1682632.75') para float positivo."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val, 2) if (val > 0 and val == val and abs(val) < 1e15) else None
    txt = str(raw or "").strip()
    if not txt:
        return None
    cleaned = re.sub(r"[^\d,.\-]", "", txt)
    if not cleaned or cleaned in ("-", ".", ","):
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val <= 0 or val != val or abs(val) >= 1e15:
        return None
    return round(val, 2)


def get_dashboard_html() -> str:
    """Carrega o Dashboard Stitch oficial se disponível em static/stitch_dashboard.html, ou fallback."""
    stitch_path = STATIC_DIR / "stitch_dashboard.html"
    if stitch_path.exists():
        return stitch_path.read_text(encoding="utf-8")
    return _get_fallback_dashboard_html()


def _get_fallback_dashboard_html() -> str:
    """Página mínima quando static/stitch_dashboard.html não está no pacote (deploy quebrado)."""
    return (
        '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Radar de Pautas de Imperatriz</title></head>"
        '<body style="font-family:system-ui,sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem">'
        "<h1>Radar de Pautas de Imperatriz</h1>"
        "<p>O painel não foi encontrado neste servidor (static/stitch_dashboard.html). "
        "A API continua em <a href=\"/api/stats\">/api/stats</a>.</p></body></html>"
    )


def pncp_cobertura_registrada(db: Any) -> Optional[Dict[str, Any]]:
    """Lê do banco se a sincronização PNCP percorreu todo o período (carga completa).

    Usa o estado persistido pela sincronização em lotes (`get_pncp_sync_state`), quando o
    backend o oferece. Sem esse registro devolve None, e o cruzamento trata ausências como
    inconclusivas em vez de afirmar que o contrato não está no PNCP.
    """
    getter = getattr(db, "get_pncp_sync_state", None)
    if not callable(getter):
        return None
    try:
        estado = getter() or {}
    except Exception as exc:  # estado indisponível não pode virar "cobertura completa"
        logger.warning("Estado da sincronização PNCP indisponível: %s", exc)
        return None
    if not isinstance(estado, dict) or not estado:
        return None
    carga_ok = bool(estado.get("carga_completa_concluida"))
    pendente = estado.get("cursor_pendente")
    carga_pendente = isinstance(pendente, dict) and pendente.get("modo") == "carga_completa"
    completa = carga_ok and not carga_pendente
    motivo = ""
    if not carga_ok:
        motivo = "carga completa do PNCP ainda não concluída"
    elif carga_pendente:
        motivo = "nova carga completa do PNCP em andamento"
    return {
        "completa": completa,
        "truncada": False,
        "anos": list(estado.get("carga_completa_anos") or []),
        "motivo": motivo,
        "ultima_data_sincronizada": str(estado.get("ultima_data_sincronizada") or ""),
    }
