"""
Regras das notificações push: só o urgente na hora, resumo às 7h e silêncio à noite.

Antes cada rodada com pauta nova (a cada 30 min) e cada lote de contratos do PNCP mandava um
push. Agora (horário de Imperatriz, UTC-3):

- na hora só vão as pautas **críticas**: urgência "crítica" da triagem (fato grave e recente em
  Imperatriz ou região, no título, com fonte que não é só pista) ou `emergencia_sinalizada`;
- o resto (pautas comuns e contratos do PNCP) espera o **resumo das 7h**, um push por dia com o
  que chegou nas últimas 24 h, as mais relevantes primeiro;
- **silêncio** das 22h às 6h: nada é enviado, exceto pauta crítica (dá para desligar a exceção).

Variáveis: `RADAR_PUSH_REGRAS` (padrão `1`; `0` volta ao aviso a cada rodada),
`RADAR_PUSH_SILENCIO` (padrão `22-6`; vazio desliga), `RADAR_PUSH_RESUMO_HORA` (padrão `7`),
`RADAR_PUSH_CRITICO_NO_SILENCIO` (padrão `1`).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.config import mask_secrets

logger = logging.getLogger("radar_imperatriz.push_regras")

FUSO_LOCAL = timezone(timedelta(hours=-3))
JANELA_RESUMO_HORAS = 3  # o resumo sai entre 7h e 10h (se o servidor estava dormindo às 7h)
ARQUIVO_ESTADO = os.path.join(tempfile.gettempdir(), "radar-push-resumo.json")


def _env_bool(nome: str, padrao: bool) -> bool:
    v = os.environ.get(nome, "").strip().lower()
    if not v:
        return padrao
    return v not in ("0", "nao", "não", "false", "off")


def regras_ligadas() -> bool:
    return _env_bool("RADAR_PUSH_REGRAS", True)


def silencio() -> Optional[Tuple[int, int]]:
    """(início, fim) em horas locais, ou None se desligado."""
    bruto = os.environ.get("RADAR_PUSH_SILENCIO", "22-6").strip()
    if not bruto:
        return None
    try:
        ini, fim = (int(x) for x in bruto.split("-", 1))
    except ValueError:
        return (22, 6)
    if not (0 <= ini <= 23 and 0 <= fim <= 23) or ini == fim:
        return None
    return (ini, fim)


def hora_resumo() -> int:
    try:
        h = int(os.environ.get("RADAR_PUSH_RESUMO_HORA", "7"))
    except ValueError:
        return 7
    return h if 0 <= h <= 23 else 7


def critico_fura_silencio() -> bool:
    return _env_bool("RADAR_PUSH_CRITICO_NO_SILENCIO", True)


def agora_local(relogio: Callable[[], float] = time.time) -> datetime:
    return datetime.fromtimestamp(relogio(), FUSO_LOCAL)


def em_silencio(momento: datetime) -> bool:
    faixa = silencio()
    if faixa is None:
        return False
    ini, fim = faixa
    h = momento.hour
    return (ini <= h or h < fim) if ini > fim else (ini <= h < fim)


def descricao() -> Dict[str, Any]:
    """Resumo das regras para o painel (texto curto) e para a API."""
    faixa = silencio()
    ligadas = regras_ligadas()
    if not ligadas:
        texto = "Aviso a cada rodada com pauta nova ou contrato novo."
    else:
        partes = ["Na hora, só pauta urgente", f"resumo às {hora_resumo()}h"]
        if faixa:
            partes.append(f"silêncio das {faixa[0]}h às {faixa[1]}h" + (" (urgente passa)" if critico_fura_silencio() else ""))
        texto = "; ".join(partes) + "."
    return {
        "regras": ligadas,
        "resumo_hora": hora_resumo(),
        "silencio": list(faixa) if faixa else None,
        "critico_no_silencio": critico_fura_silencio(),
        "texto": texto,
    }


# ---------------------------------------------------------------------------
# Pauta crítica
# ---------------------------------------------------------------------------
def e_critica(pauta: Dict[str, Any]) -> bool:
    """Urgência "crítica" na triagem, ou emergência sinalizada pela coleta com urgência "hoje".

    A marca `emergencia_sinalizada` sozinha não basta: ela também aparece em matéria de serviço
    ("para quem ligar") e em fato de outro estado, que não pedem aviso fora de hora.
    """
    from src.triagem import URGENCIA_CRITICA, URGENCIA_HOJE, classificar

    try:
        urgencia = classificar(pauta).get("urgencia")
    except Exception:  # noqa: BLE001 - triagem não pode derrubar a coleta
        return False
    if urgencia == URGENCIA_CRITICA:
        return True
    emerg = str(pauta.get("emergencia_sinalizada") or "").strip().lower() in ("1", "true", "sim")
    return emerg and urgencia == URGENCIA_HOJE


def criticas(pautas: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    return [
        {"id": str(p.get("id_pauta") or ""), "titulo": str(p.get("titulo_jornalistico") or "")}
        for p in pautas
        if p.get("id_pauta") and e_critica(p)
    ]


# ---------------------------------------------------------------------------
# Decisão por rodada
# ---------------------------------------------------------------------------
def filtrar_resultado(tarefa: str, resultado: Dict[str, Any], momento: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Resultado a notificar agora (talvez reduzido às críticas), ou None para esperar o resumo.

    O que fica para depois é guardado (contratos do PNCP) para o resumo das 7h; as pautas o
    resumo relê do banco.
    """
    if not regras_ligadas():
        return resultado
    momento = momento or agora_local()
    if tarefa == "varredura":
        crit = [c for c in (resultado.get("pautas_novas_criticas") or []) if c.get("id")]
        if not crit:
            return None
        if em_silencio(momento) and not critico_fura_silencio():
            return None
        return {
            "pautas_novas": len(crit),
            "pautas_novas_titulos": [c.get("titulo", "") for c in crit][:3],
            "pautas_novas_ids": [c["id"] for c in crit],
            "urgente": True,
        }
    if tarefa == "pncp":
        n = int(resultado.get("inseridos") or 0)
        if n > 0 and resultado.get("modo") == "incremental":
            guardar_pncp(n, momento)
        return None
    return resultado


# ---------------------------------------------------------------------------
# Estado do resumo (arquivo temporário: some se o servidor for trocado, o que só faz o resumo
# perder a contagem do PNCP daquele dia; as pautas vêm do banco)
# ---------------------------------------------------------------------------
def _ler_estado(arquivo: str) -> Dict[str, Any]:
    try:
        with open(arquivo, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar_estado(arquivo: str, estado: Dict[str, Any]) -> None:
    try:
        with open(arquivo, "w", encoding="utf-8") as f:
            json.dump(estado, f)
    except OSError as exc:
        logger.warning("Não gravei o estado do resumo das notificações: %s", exc)


def guardar_pncp(n: int, momento: datetime, arquivo: Optional[str] = None) -> None:
    arquivo = arquivo or ARQUIVO_ESTADO
    estado = _ler_estado(arquivo)
    estado["pncp_pendentes"] = int(estado.get("pncp_pendentes") or 0) + int(n)
    _gravar_estado(arquivo, estado)


def _chegou_em(p: Dict[str, Any]) -> Optional[datetime]:
    texto = str(p.get("data_hora_coleta") or "").strip()
    if not texto:
        return None
    try:
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(FUSO_LOCAL) if dt.tzinfo else dt.astimezone().astimezone(FUSO_LOCAL)


def montar_resumo(pautas: List[Dict[str, Any]], pncp_novos: int, momento: datetime) -> Optional[Dict[str, Any]]:
    """Push do resumo diário: pautas ativas que chegaram nas últimas 24 h + contratos do PNCP."""
    from src.triagem import classificar
    from src.web_push import _cortar, url_pautas_novas

    desde = momento - timedelta(hours=24)
    novas = [p for p in pautas if (c := _chegou_em(p)) is not None and c >= desde and not p.get("arquivada")]
    if not novas and pncp_novos <= 0:
        return None

    def chave(p: Dict[str, Any]) -> Tuple[float, float]:
        try:
            rel = float(classificar(p).get("relevancia") or 0)
        except Exception:  # noqa: BLE001
            rel = 0.0
        return (-rel, -float(p.get("pontuacao_editorial") or 0))

    novas.sort(key=chave)
    partes = []
    if novas:
        partes.append("1 pauta nova" if len(novas) == 1 else f"{len(novas)} pautas novas")
    if pncp_novos > 0:
        partes.append("1 contrato no PNCP" if pncp_novos == 1 else f"{pncp_novos} contratos no PNCP")
    linhas = [f"• {_cortar(p.get('titulo_jornalistico'), 90)}" for p in novas[:3]]
    return {
        "title": f"Resumo das {momento.hour}h: " + " e ".join(partes),
        "body": "\n".join(linhas) or "Abra o painel para ver.",
        "url": url_pautas_novas([p.get("id_pauta") for p in novas]) if novas else "/#pncp",
        "tag": "radar-resumo",
    }


def resumo_se_hora(
    db_factory: Callable[[], Any],
    enviar: Optional[Callable[[Any, Dict[str, Any]], Dict[str, int]]] = None,
    relogio: Callable[[], float] = time.time,
    arquivo: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Chamado pelo agendador do servidor a cada poucos minutos. Manda o resumo uma vez por dia,
    entre a hora do resumo e 3 h depois. Nunca lança."""
    arquivo = arquivo or ARQUIVO_ESTADO
    try:
        if not regras_ligadas():
            return None
        momento = agora_local(relogio)
        h0 = hora_resumo()
        if not (h0 <= momento.hour < h0 + JANELA_RESUMO_HORAS):
            return None
        hoje = momento.date().isoformat()
        estado = _ler_estado(arquivo)
        if estado.get("ultimo_resumo") == hoje:
            return None
        from src import web_push

        if enviar is None:
            if not web_push.push_configurado():
                return None
            enviar = web_push.enviar_para_todos
        db = db_factory()
        pautas = db.get_all_pautas(incluir_arquivadas=False)
        payload = montar_resumo(pautas, int(estado.get("pncp_pendentes") or 0), momento)
        estado.update({"ultimo_resumo": hoje, "pncp_pendentes": 0})
        _gravar_estado(arquivo, estado)
        if payload is None:
            return None
        tot = enviar(db, payload)
        logger.info("Push do resumo diário: %s", tot)
        return payload
    except Exception as exc:  # noqa: BLE001
        logger.warning("Resumo diário das notificações falhou: %s", mask_secrets(str(exc)))
        return None
