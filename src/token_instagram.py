"""
Validade do token do Instagram (INSTAGRAM_GRAPH_TOKEN) e aviso antes de ele vencer.

O token de usuário de longa duração da Meta vale 60 dias. Quando vence, a coleta dos perfis
do Instagram para e só se nota dias depois. Este módulo:

- pergunta à Meta quando o token vence (`debug_token`, o próprio token como credencial),
  no máximo a cada 6 h;
- aceita `INSTAGRAM_TOKEN_EXPIRA_EM=AAAA-MM-DD` como reserva (ou para forçar a data);
- classifica: ok, atenção (até 14 dias), crítico (até 3 dias) ou vencido;
- manda um push por dia (às 9h ou depois, horário de Imperatriz) quando faltam 14, 7, 3, 2, 1
  ou 0 dias, e todo dia depois de vencido.

O valor do token nunca sai daqui: a rota do painel só recebe data e situação.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from src.config import mask_secrets

logger = logging.getLogger("radar_imperatriz.token_instagram")

# Imperatriz (MA) não tem horário de verão: UTC-3 o ano todo.
FUSO_LOCAL = timezone(timedelta(hours=-3))
DIAS_ATENCAO = 14
DIAS_CRITICO = 3
DIAS_QUE_AVISAM = {14, 7, 3, 2, 1, 0}
HORA_AVISO = 9
CACHE_SEGUNDOS = 6 * 3600.0
CACHE_FALHA_SEGUNDOS = 30 * 60.0

AbrirFn = Callable[[str, int], Dict[str, Any]]


def _abrir_urllib(url: str, timeout: int) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "RadarItz/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL fixa da Graph API
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8") or "{}")
        except ValueError:
            return {"error": {"message": f"HTTP {exc.code}"}}


def consultar_meta(token: str, abrir: AbrirFn = _abrir_urllib, timeout: int = 15) -> Optional[datetime]:
    """Data de vencimento informada pela Meta; None se a Meta diz que não vence (expires_at 0).

    Lança RuntimeError se a Meta não responder ou recusar o token.
    """
    from src.instagram_client import GRAPH_BASE_URL

    query = urllib.parse.urlencode({"input_token": token, "access_token": token})
    dados = abrir(f"{GRAPH_BASE_URL}/debug_token?{query}", timeout)
    if not isinstance(dados, dict) or "data" not in dados:
        erro = (dados or {}).get("error", {}) if isinstance(dados, dict) else {}
        raise RuntimeError(mask_secrets(str(erro.get("message") or "resposta sem 'data'")))
    info = dados["data"] or {}
    if info.get("is_valid") is False:
        venc = int(info.get("expires_at") or 0)
        if venc > 0:
            return datetime.fromtimestamp(venc, timezone.utc)
        raise RuntimeError("a Meta diz que o token não é válido")
    venc = int(info.get("expires_at") or 0)
    if venc <= 0:
        return None
    return datetime.fromtimestamp(venc, timezone.utc)


def _data_da_variavel() -> Optional[datetime]:
    raw = os.environ.get("INSTAGRAM_TOKEN_EXPIRA_EM", "").strip()
    if not raw:
        return None
    try:
        d = date.fromisoformat(raw[:10])
    except ValueError:
        logger.warning("INSTAGRAM_TOKEN_EXPIRA_EM inválida (%r); use AAAA-MM-DD", raw)
        return None
    return datetime(d.year, d.month, d.day, 23, 59, tzinfo=FUSO_LOCAL)


def classificar(expira_em: Optional[datetime], agora: datetime) -> Dict[str, Any]:
    """Situação para o painel a partir da data de vencimento."""
    if expira_em is None:
        return {"nivel": "ok", "dias_restantes": None, "expira_em": None}
    dias = (expira_em.astimezone(FUSO_LOCAL).date() - agora.astimezone(FUSO_LOCAL).date()).days
    if expira_em <= agora:
        nivel = "vencido"
    elif dias <= DIAS_CRITICO:
        nivel = "critico"
    elif dias <= DIAS_ATENCAO:
        nivel = "atencao"
    else:
        nivel = "ok"
    return {"nivel": nivel, "dias_restantes": dias, "expira_em": expira_em.astimezone(timezone.utc).isoformat()}


def mensagem(sit: Dict[str, Any]) -> str:
    nivel = sit.get("nivel")
    dias = sit.get("dias_restantes")
    if nivel == "vencido":
        return "O token do Instagram venceu: a coleta dos perfis parou. Gere um novo e troque INSTAGRAM_GRAPH_TOKEN no Render."
    if nivel in ("atencao", "critico") and dias is not None:
        quando = "hoje" if dias == 0 else ("amanhã" if dias == 1 else f"em {dias} dias")
        return f"O token do Instagram vence {quando}. Gere um novo e troque INSTAGRAM_GRAPH_TOKEN no Render."
    if nivel == "desconhecido":
        return "Não foi possível saber quando o token do Instagram vence."
    return ""


class MonitorToken:
    """Guarda a última consulta à Meta e decide quando avisar."""

    def __init__(
        self,
        abrir: AbrirFn = _abrir_urllib,
        relogio: Callable[[], float] = time.time,
        arquivo_aviso: Optional[str] = None,
    ) -> None:
        self.abrir = abrir
        self.relogio = relogio
        self._lock = threading.Lock()
        self._cache: Optional[Dict[str, Any]] = None
        self._cache_ate = 0.0
        self.arquivo_aviso = arquivo_aviso if arquivo_aviso is not None else os.path.join(
            tempfile.gettempdir(), "radar-aviso-token-instagram.txt"
        )

    def situacao(self, forcar: bool = False) -> Dict[str, Any]:
        token = os.environ.get("INSTAGRAM_GRAPH_TOKEN", "").strip()
        agora_ts = self.relogio()
        agora = datetime.fromtimestamp(agora_ts, timezone.utc)
        # Com o Monid ligado o token da Meta não é usado: não há o que avisar.
        if not token or os.environ.get("MONID_API_KEY", "").strip():
            return {"configurado": False, "nivel": "sem_token", "dias_restantes": None,
                    "expira_em": None, "origem": None, "mensagem": ""}
        with self._lock:
            if not forcar and self._cache is not None and agora_ts < self._cache_ate:
                base = self._cache
            else:
                base = self._consultar(token)
                self._cache = base
                self._cache_ate = agora_ts + (CACHE_FALHA_SEGUNDOS if base.get("erro") else CACHE_SEGUNDOS)
        if base.get("origem") is None:
            sit = {"nivel": "desconhecido", "dias_restantes": None, "expira_em": None}
        else:
            sit = classificar(base.get("expira_dt"), agora)
        sit.update({"configurado": True, "origem": base.get("origem"), "verificado_em": base.get("verificado_em")})
        if base.get("erro"):
            sit["erro"] = base["erro"]
        sit["mensagem"] = mensagem(sit)
        return sit

    def _consultar(self, token: str) -> Dict[str, Any]:
        verificado = datetime.fromtimestamp(self.relogio(), timezone.utc).isoformat()
        da_variavel = _data_da_variavel()
        if da_variavel is not None:
            return {"origem": "variavel", "expira_dt": da_variavel, "verificado_em": verificado}
        try:
            return {"origem": "meta", "expira_dt": consultar_meta(token, self.abrir), "verificado_em": verificado}
        except Exception as exc:  # noqa: BLE001 - qualquer falha vira "desconhecido"
            erro = mask_secrets(str(exc))[:200]
            logger.warning("Validade do token do Instagram não consultada: %s", erro)
            return {"origem": None, "expira_dt": None, "verificado_em": verificado, "erro": erro}

    # ------------------------------------------------------------------ aviso diário

    def aviso_do_dia(self) -> Optional[Dict[str, Any]]:
        """Payload do push de hoje, ou None (fora do horário, sem motivo ou já enviado hoje)."""
        agora_local = datetime.fromtimestamp(self.relogio(), FUSO_LOCAL)
        if agora_local.hour < HORA_AVISO:
            return None
        hoje = agora_local.date().isoformat()
        if self._ultimo_aviso() == hoje:
            return None
        sit = self.situacao()
        nivel = sit.get("nivel")
        dias = sit.get("dias_restantes")
        if nivel == "vencido" or (nivel in ("atencao", "critico") and dias in DIAS_QUE_AVISAM):
            return {
                "title": "Token do Instagram vencido" if nivel == "vencido" else "Token do Instagram vai vencer",
                "body": sit["mensagem"],
                "url": "/?aba=feed#alertas",
                "tag": "radar-token-instagram",
            }
        return None

    def marcar_avisado(self) -> None:
        hoje = datetime.fromtimestamp(self.relogio(), FUSO_LOCAL).date().isoformat()
        try:
            with open(self.arquivo_aviso, "w", encoding="utf-8") as f:
                f.write(hoje)
        except OSError as exc:
            logger.warning("Não gravei a data do aviso do token: %s", exc)

    def _ultimo_aviso(self) -> str:
        try:
            with open(self.arquivo_aviso, "r", encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return ""


MONITOR = MonitorToken()


def avisar_se_preciso(
    db_factory: Callable[[], Any],
    monitor: Optional[MonitorToken] = None,
    enviar: Optional[Callable[[Any, Dict[str, Any]], Dict[str, int]]] = None,
) -> Optional[Dict[str, Any]]:
    """Chamado pelo agendador do servidor. Nunca lança."""
    monitor = monitor or MONITOR
    try:
        payload = monitor.aviso_do_dia()
        if payload is None:
            return None
        from src import web_push

        if enviar is None:
            if not web_push.push_configurado():
                return None
            enviar = web_push.enviar_para_todos
        tot = enviar(db_factory(), payload)
        monitor.marcar_avisado()
        logger.info("Push do token do Instagram: %s", tot)
        return payload
    except Exception as exc:  # noqa: BLE001
        logger.warning("Aviso do token do Instagram falhou: %s", mask_secrets(str(exc)))
        return None
