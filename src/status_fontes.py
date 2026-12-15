"""
Status real de cada fonte, a partir do que a coleta gravou.

Antes o painel mostrava todas as fontes como "Ativas" (o selo contava o cadastro) e marcava
"ONLINE" qualquer fonte que não tivesse "bloqueio" no texto, mesmo quando a última consulta
tinha falhado. Aqui a situação sai de quatro campos da tabela `fontes`:

- `ultima_consulta`: quando a varredura tentou ler a fonte;
- `ultima_coleta_sucesso`: quando a leitura deu certo pela última vez;
- `erro_identificado`: o motivo da última falha (vazio quando deu certo);
- `situacao_funcionamento`: o texto gravado pela coleta ("Ativa e acessível", "Falha na Graph API"...).

Estados:
- `ok`: a última consulta deu certo e é recente;
- `falhando`: a última consulta falhou (ou só a cópia verificada foi lida);
- `parada`: a varredura não consulta esta fonte há mais de `RADAR_FONTE_PARADA_HORAS` (3 h);
- `aguardando`: falta credencial (Instagram sem token);
- `nunca`: cadastrada e ainda não consultada.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

PARADA_HORAS_PADRAO = 3.0

ROTULOS = {
    "ok": "Funcionando",
    "falhando": "Falhando",
    "parada": "Sem consulta recente",
    "aguardando": "Aguardando credencial",
    "nunca": "Nunca consultada",
}

# Ordem para listar: o que pede ação primeiro.
ORDEM = {"falhando": 0, "parada": 1, "aguardando": 2, "nunca": 3, "ok": 4}


def _parada_horas() -> float:
    try:
        return max(0.5, float(os.environ.get("RADAR_FONTE_PARADA_HORAS", "") or PARADA_HORAS_PADRAO))
    except ValueError:
        return PARADA_HORAS_PADRAO


def _data(valor: Any) -> Optional[datetime]:
    """Lê as datas gravadas pela coleta. Sem fuso = horário do servidor (o mesmo de `agora`)."""
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        dt = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _ha(delta_s: float) -> str:
    minutos = int(delta_s // 60)
    if minutos < 1:
        return "agora"
    if minutos < 60:
        return f"há {minutos} min"
    horas = minutos // 60
    if horas < 48:
        return f"há {horas} h"
    return f"há {horas // 24} dias"


def classificar(fonte: Dict[str, Any], agora: Optional[datetime] = None) -> Dict[str, Any]:
    """Situação real de uma fonte: estado, rótulo curto e uma frase de detalhe."""
    agora = agora or datetime.now()
    if agora.tzinfo is not None:
        agora = agora.astimezone(timezone.utc).replace(tzinfo=None)
    situacao = str(fonte.get("situacao_funcionamento") or "")
    erro = str(fonte.get("erro_identificado") or "").strip()
    consulta = _data(fonte.get("ultima_consulta"))
    sucesso = _data(fonte.get("ultima_coleta_sucesso"))
    sit_baixa = situacao.lower()

    if "aguardando credencial" in sit_baixa:
        estado = "aguardando"
    elif consulta is None:
        estado = "nunca"
    elif (
        erro
        or "falha" in sit_baixa
        or "bloqueio" in sit_baixa
        or "fora do ar" in sit_baixa
        or sucesso is None
        or sucesso < consulta
    ):
        estado = "falhando"
    elif (agora - consulta).total_seconds() > _parada_horas() * 3600:
        estado = "parada"
    else:
        estado = "ok"

    partes: List[str] = []
    if estado == "falhando":
        if sucesso is not None:
            partes.append(f"Último sucesso {_ha((agora - sucesso).total_seconds())}")
        else:
            partes.append("Nunca coletou com sucesso")
        if erro:
            partes.append(erro[:160])
    elif estado == "parada" and consulta is not None:
        partes.append(f"Última consulta {_ha((agora - consulta).total_seconds())}")
    elif estado == "ok" and sucesso is not None:
        partes.append(f"Coletou {_ha((agora - sucesso).total_seconds())}")
    elif estado == "aguardando":
        partes.append(erro[:160] or situacao)

    return {
        "estado": estado,
        "rotulo": ROTULOS[estado],
        "detalhe": " · ".join(p for p in partes if p),
        "ultima_consulta": fonte.get("ultima_consulta") or "",
        "ultimo_sucesso": fonte.get("ultima_coleta_sucesso") or "",
    }


def com_status(fontes: Iterable[Dict[str, Any]], agora: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Cópias das fontes com `status_real`, as que pedem ação primeiro (ordem estável)."""
    saida = []
    for f in fontes:
        item = dict(f)
        item["status_real"] = classificar(f, agora)
        saida.append(item)
    saida.sort(key=lambda f: ORDEM[f["status_real"]["estado"]])
    return saida


def resumo(fontes_com_status: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    cont = {k: 0 for k in ROTULOS}
    for f in fontes_com_status:
        cont[f["status_real"]["estado"]] += 1
    cont["total"] = sum(cont[k] for k in ROTULOS)
    return cont
