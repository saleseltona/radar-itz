"""
Varredura em processo separado e de baixa prioridade.

No Render Free o serviço tem 0,15 de CPU. A varredura leva ~8 minutos de CPU cheia a cada
30 minutos; rodando numa thread do próprio servidor web ela disputava a CPU (e o GIL do
Python) com as rotas do painel, e o Feed de Pautas ficava dezenas de segundos em branco.

Aqui a varredura roda num processo filho com `nice 19`: o sistema operacional sempre
atende primeiro o servidor web, e a varredura usa a CPU que sobra. O filho grava direto no
banco; ao terminar, o processo do servidor descarta o cache de tabelas para o painel ler
os dados novos.

`RADAR_VARREDURA_PROCESSO=0` volta ao modo antigo (mesma thread do servidor).
"""
from __future__ import annotations

import json
import logging
import multiprocessing
import os
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("radar_imperatriz.ciclo_isolado")

PRIORIDADE_FILHO = 19
# Margem bem acima da duração normal (~8 min); só protege contra um filho travado.
PRAZO_PADRAO_SEGUNDOS = 45 * 60


def processo_separado_habilitado() -> bool:
    raw = os.environ.get("RADAR_VARREDURA_PROCESSO", "").strip().lower()
    return raw not in ("0", "false", "nao", "não", "off")


def _baixar_prioridade(incremento: int = PRIORIDADE_FILHO) -> None:
    try:
        os.nice(incremento)
    except (AttributeError, OSError):  # Windows ou ambiente que não deixa: segue normal
        pass


def _para_json(valor: Any) -> Any:
    """O resultado atravessa processos: só tipos simples (o que não for vira texto)."""
    return json.loads(json.dumps(valor, ensure_ascii=False, default=str))


def _alvo_filho(conexao: Any, modo: str, consultas: Optional[List[str]]) -> None:
    _baixar_prioridade()
    try:
        from main import run_radar_cycle

        resultado = run_radar_cycle(modo=modo, consultas_adicionais=consultas)
        conexao.send(("ok", _para_json(resultado or {})))
    except BaseException as exc:  # noqa: BLE001 - o pai precisa saber de qualquer falha
        try:
            conexao.send(("erro", f"{type(exc).__name__}: {exc}"[:500]))
        except Exception:  # noqa: BLE001
            pass
    finally:
        conexao.close()


class FalhaVarreduraIsolada(RuntimeError):
    """A varredura no processo filho falhou ou terminou sem responder."""


def executar_em_processo(
    modo: str = "web",
    consultas: Optional[List[str]] = None,
    prazo_segundos: float = PRAZO_PADRAO_SEGUNDOS,
    ao_terminar: Optional[Callable[[], None]] = None,
    alvo: Callable[..., None] = _alvo_filho,
    contexto: Optional[Any] = None,
) -> Dict[str, Any]:
    """Roda a varredura num processo filho de baixa prioridade e devolve o resultado dele.

    `ao_terminar` é chamado sempre (sucesso ou falha), para descartar caches do servidor.
    """
    ctx = contexto or multiprocessing.get_context("spawn")
    leitura, escrita = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=alvo, args=(escrita, modo, consultas), name="radar-varredura", daemon=True)
    try:
        proc.start()
        escrita.close()  # só o filho escreve; assim o recv percebe se ele morrer
        try:
            if leitura.poll(prazo_segundos):
                status, carga = leitura.recv()
            else:
                status, carga = "erro", f"a varredura passou de {int(prazo_segundos)} s e foi interrompida"
        except EOFError:
            status, carga = "erro", None
        proc.join(timeout=10)
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=5)
        if status == "ok":
            return carga if isinstance(carga, dict) else {}
        motivo = carga or f"o processo da varredura terminou sem resposta (código {proc.exitcode})"
        raise FalhaVarreduraIsolada(str(motivo))
    finally:
        leitura.close()
        if ao_terminar is not None:
            try:
                ao_terminar()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Limpeza após a varredura falhou: %s", exc)
