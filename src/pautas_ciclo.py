"""Lista de pautas de uma varredura: lida inteira uma vez por ciclo e mantida em dia.

Antes, cada varredura baixava a tabela `pautas` inteira três vezes (deduplicação, feed em
cascata e clipping), e cada leitura completa custa alguns MB de tráfego de saída do Supabase.
Aqui a tabela é lida uma vez no começo; depois das gravações do ciclo só as pautas que mudaram
são relidas pelo id, e as marcas de arquivamento vêm da tabela pequena `pautas_arquivadas`.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set


def _chave_recentes(p: Dict[str, Any]) -> tuple:
    data = str(p.get("data_publicacao") or str(p.get("data_hora_coleta") or "")[:10])
    return (data, int(p.get("pontuacao_editorial") or 0))


def ordenar_recentes(pautas: List[Dict[str, Any]]) -> None:
    """Mesma ordem de get_all_pautas(order_by="recentes") nos dois bancos."""
    pautas.sort(key=lambda p: str(p.get("id_pauta") or ""))
    pautas.sort(key=_chave_recentes, reverse=True)


class PautasDoCiclo:
    def __init__(self, db: Any) -> None:
        self.db = db
        self.lista: List[Dict[str, Any]] = db.get_all_pautas(incluir_arquivadas=True)
        self.leituras_completas = 1
        self._alteradas: Set[str] = set()

    def marcar_alteradas(self, ids: Iterable[str]) -> None:
        self._alteradas.update(str(i) for i in ids if i)

    def atualizar(self) -> List[Dict[str, Any]]:
        """Relê só as pautas gravadas no ciclo e as marcas de arquivamento; devolve a lista."""
        buscar = getattr(self.db, "get_pautas_por_ids", None)
        if not callable(buscar):
            # Banco sem leitura por id (testes antigos): volta ao comportamento anterior.
            self.lista[:] = self.db.get_all_pautas(incluir_arquivadas=True)
            self.leituras_completas += 1
            self._alteradas.clear()
            return self.lista
        if self._alteradas:
            novas = {str(p.get("id_pauta") or ""): p for p in buscar(sorted(self._alteradas))}
            presentes: Set[str] = set()
            for i, p in enumerate(self.lista):
                pid = str(p.get("id_pauta") or "")
                if pid in novas:
                    self.lista[i] = novas[pid]
                    presentes.add(pid)
            self.lista.extend(p for pid, p in novas.items() if pid not in presentes)
            self._alteradas.clear()
        self._atualizar_arquivadas()
        ordenar_recentes(self.lista)
        return self.lista

    def _atualizar_arquivadas(self) -> None:
        ler = getattr(self.db, "get_all_pautas_arquivadas", None)
        if not callable(ler):
            return
        arq = {str(r.get("id_pauta") or ""): r for r in ler() if r.get("id_pauta")}
        for p in self.lista:
            r = arq.get(str(p.get("id_pauta") or ""))
            p["arquivada"] = r is not None
            p["motivo_arquivamento"] = str((r or {}).get("motivo") or "")
