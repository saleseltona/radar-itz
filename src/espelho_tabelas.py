"""
Espelho local das tabelas grandes do Supabase: baixa a tabela inteira uma vez e, depois,
só as linhas que mudaram.

Antes, cada leitura de `pautas` (painel, feed, varredura) baixava a tabela inteira, uns 5,7 MB
em dez/2026, e isso estourou a cota de tráfego do plano grátis do Supabase. Agora:

- a primeira leitura do processo baixa tudo, em ordem estável pela chave;
- as seguintes pedem só `atualizado_em >= marca - margem` (a coluna é mantida por um gatilho
  no banco, ver supabase/migrations/20261209_atualizado_em_espelho.sql);
- uma contagem exata (resposta vazia, só o cabeçalho) diz se alguma linha sumiu; só então a
  lista de chaves é baixada para tirar as apagadas;
- o espelho fica salvo num arquivo do servidor, então o processo filho da varredura (que nasce
  vazio a cada 30 min) e o servidor web compartilham a mesma cópia;
- de tempos em tempos (padrão 6 h) a tabela é relida inteira, por segurança.

Se o banco ainda não tem a coluna `atualizado_em`, o espelho se desliga sozinho e tudo volta a
ser lido inteiro, como antes. `RADAR_ESPELHO=0` também desliga.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger("radar_imperatriz.espelho")

COLUNA_MARCA = "atualizado_em"
# Linhas gravadas um pouco antes da última marca (relógios, gravações em andamento) são relidas.
MARGEM_PADRAO_S = 300.0
RECARGA_COMPLETA_PADRAO_S = 6 * 3600.0
VERSAO_ARQUIVO = 1

# Tabela -> coluna que identifica a linha. Só tabelas grandes lidas inteiras com frequência.
TABELAS_ESPELHADAS: Dict[str, str] = {
    "pautas": "id_pauta",
    "pendencias_apuracao": "id_pauta",
}


def espelho_habilitado() -> bool:
    raw = os.environ.get("RADAR_ESPELHO", "").strip().lower()
    return raw not in ("0", "false", "nao", "não", "off")


def _env_float(nome: str, padrao: float) -> float:
    try:
        return max(0.0, float(os.environ.get(nome, "") or padrao))
    except ValueError:
        return padrao


def _pasta_padrao() -> str:
    return os.environ.get("RADAR_ESPELHO_DIR") or os.path.join(tempfile.gettempdir(), "radar-espelho")


def _ler_marca(valor: Any) -> Optional[datetime]:
    if not valor:
        return None
    try:
        texto = str(valor).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class ColunaMarcaAusente(RuntimeError):
    """O banco ainda não tem a coluna `atualizado_em` nesta tabela."""


class EspelhoTabela:
    """Cópia local de uma tabela, posta em dia só com as linhas que mudaram.

    `cliente` precisa de `_select(tabela, params, fetch_all, page_size)` e `count(tabela)`
    (os do SupabaseRestClient).
    """

    def __init__(
        self,
        base: str,
        tabela: str,
        chave: str,
        pasta: Optional[str] = None,
        margem_s: Optional[float] = None,
        recarga_completa_s: Optional[float] = None,
        relogio: Callable[[], float] = time.time,
    ) -> None:
        self.base = base
        self.tabela = tabela
        self.chave = chave
        self.margem = timedelta(
            seconds=_env_float("RADAR_ESPELHO_MARGEM_S", MARGEM_PADRAO_S) if margem_s is None else margem_s
        )
        self.recarga_completa_s = (
            _env_float("RADAR_ESPELHO_RECARGA_S", RECARGA_COMPLETA_PADRAO_S)
            if recarga_completa_s is None
            else float(recarga_completa_s)
        )
        self.relogio = relogio
        self.desligado = False
        self._lock = threading.Lock()
        self._linhas: Dict[str, Dict[str, Any]] = {}
        self._marca: Optional[datetime] = None
        self._carga_completa_em: Optional[float] = None
        pasta = pasta if pasta is not None else _pasta_padrao()
        nome_base = hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]
        self.arquivo: Optional[str] = (
            os.path.join(pasta, f"{nome_base}-{tabela}.json") if pasta else None
        )
        self._mtime_arquivo: Optional[float] = None
        # Contadores simples, úteis em testes e para o log.
        self.cargas_completas = 0
        self.leituras_parciais = 0

    # ------------------------------------------------------------------ leitura

    def ler(self, cliente: Any) -> List[Dict[str, Any]]:
        """Linhas da tabela em ordem da chave, postas em dia com o banco."""
        with self._lock:
            if self.desligado:
                return cliente._select(self.tabela, None, True, 1000)
            self._carregar_arquivo_se_mais_novo()
            mudou = False
            try:
                if self._precisa_carga_completa():
                    self._carga_completa(cliente)
                    mudou = True
                else:
                    mudou = self._por_em_dia(cliente)
            except ColunaMarcaAusente:
                logger.warning(
                    "Espelho de %s desligado: o banco ainda não tem a coluna %s. "
                    "Rode supabase/migrations/20261209_atualizado_em_espelho.sql para economizar tráfego.",
                    self.tabela,
                    COLUNA_MARCA,
                )
                self.desligado = True
                self._linhas.clear()
                self._apagar_arquivo()
                return cliente._select(self.tabela, None, True, 1000)
            if mudou:
                self._salvar_arquivo()
            return [dict(self._linhas[k]) for k in sorted(self._linhas)]

    def _precisa_carga_completa(self) -> bool:
        if self._marca is None or self._carga_completa_em is None:
            return True
        return self.relogio() - self._carga_completa_em >= self.recarga_completa_s

    def _carga_completa(self, cliente: Any) -> None:
        rows = cliente._select(self.tabela, {"order": f"{self.chave}.asc"}, True, 1000)
        if rows and COLUNA_MARCA not in rows[0]:
            raise ColunaMarcaAusente(self.tabela)
        self._linhas = {str(r.get(self.chave)): r for r in rows if r.get(self.chave) is not None}
        self._marca = self._maior_marca(self._linhas.values()) or datetime.now(timezone.utc)
        self._carga_completa_em = self.relogio()
        self.cargas_completas += 1

    def _por_em_dia(self, cliente: Any) -> bool:
        assert self._marca is not None
        desde = (self._marca - self.margem).isoformat()
        try:
            novas = cliente._select(
                self.tabela,
                {COLUNA_MARCA: f"gte.{desde}", "order": f"{COLUNA_MARCA}.asc,{self.chave}.asc"},
                True,
                1000,
            )
        except Exception as exc:  # noqa: BLE001 - só a coluna ausente muda o caminho
            status = getattr(exc, "status", None)
            if status == 400 and COLUNA_MARCA in str(exc):
                raise ColunaMarcaAusente(self.tabela) from exc
            raise
        self.leituras_parciais += 1
        mudou = False
        for r in novas:
            k = r.get(self.chave)
            if k is None:
                continue
            k = str(k)
            if self._linhas.get(k) != r:
                self._linhas[k] = r
                mudou = True
        maior = self._maior_marca(novas)
        if maior is not None and maior > self._marca:
            self._marca = maior
            mudou = True
        # Linhas apagadas não aparecem na busca por data: a contagem exata denuncia.
        total = cliente.count(self.tabela, {"select": self.chave})
        if total != len(self._linhas):
            chaves = cliente._select(
                self.tabela, {"select": self.chave, "order": f"{self.chave}.asc"}, True, 1000
            )
            no_banco = {str(r.get(self.chave)) for r in chaves if r.get(self.chave) is not None}
            for k in list(self._linhas):
                if k not in no_banco:
                    del self._linhas[k]
                    mudou = True
            if no_banco - set(self._linhas):
                # Linha que existe no banco e não veio pela data: relê tudo para não errar.
                self._carga_completa(cliente)
                return True
        return mudou

    @staticmethod
    def _maior_marca(rows: Any) -> Optional[datetime]:
        maior: Optional[datetime] = None
        for r in rows:
            dt = _ler_marca(r.get(COLUNA_MARCA))
            if dt is not None and (maior is None or dt > maior):
                maior = dt
        return maior

    # ------------------------------------------------------------------ arquivo

    def _carregar_arquivo_se_mais_novo(self) -> None:
        if not self.arquivo:
            return
        try:
            mtime = os.path.getmtime(self.arquivo)
        except OSError:
            return
        if self._mtime_arquivo is not None and mtime <= self._mtime_arquivo:
            return
        try:
            with open(self.arquivo, "r", encoding="utf-8") as f:
                dados = json.load(f)
        except (OSError, ValueError):
            return
        if (
            not isinstance(dados, dict)
            or dados.get("versao") != VERSAO_ARQUIVO
            or dados.get("tabela") != self.tabela
            or dados.get("chave") != self.chave
        ):
            return
        marca = _ler_marca(dados.get("marca"))
        linhas = dados.get("linhas")
        carga = dados.get("carga_completa_em")
        if marca is None or not isinstance(linhas, list) or not isinstance(carga, (int, float)):
            return
        # Só troca a cópia em memória por uma do arquivo que esteja mais adiantada.
        if self._marca is not None and marca < self._marca:
            self._mtime_arquivo = mtime
            return
        self._linhas = {str(r.get(self.chave)): r for r in linhas if isinstance(r, dict) and r.get(self.chave) is not None}
        self._marca = marca
        self._carga_completa_em = float(carga)
        self._mtime_arquivo = mtime

    def _salvar_arquivo(self) -> None:
        if not self.arquivo or self._marca is None:
            return
        try:
            os.makedirs(os.path.dirname(self.arquivo), exist_ok=True)
            temp = f"{self.arquivo}.{os.getpid()}.{threading.get_ident()}.tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "versao": VERSAO_ARQUIVO,
                        "tabela": self.tabela,
                        "chave": self.chave,
                        "marca": self._marca.isoformat(),
                        "carga_completa_em": self._carga_completa_em,
                        "linhas": list(self._linhas.values()),
                    },
                    f,
                    ensure_ascii=False,
                )
            os.replace(temp, self.arquivo)
            self._mtime_arquivo = os.path.getmtime(self.arquivo)
        except OSError as exc:
            logger.warning("Espelho de %s não foi salvo em disco: %s", self.tabela, exc)

    def _apagar_arquivo(self) -> None:
        if self.arquivo:
            try:
                os.remove(self.arquivo)
            except OSError:
                pass


_ESPELHOS: Dict[tuple, EspelhoTabela] = {}
_ESPELHOS_LOCK = threading.Lock()


def espelho_de(base: str, tabela: str) -> Optional[EspelhoTabela]:
    """Espelho compartilhado do processo para (projeto, tabela), ou None se não se aplica."""
    chave = TABELAS_ESPELHADAS.get(tabela)
    if chave is None or not espelho_habilitado():
        return None
    with _ESPELHOS_LOCK:
        esp = _ESPELHOS.get((base, tabela))
        if esp is None:
            esp = EspelhoTabela(base, tabela, chave)
            _ESPELHOS[(base, tabela)] = esp
        return esp


def params_atendidos(tabela: str, params: Optional[Dict[str, str]]) -> bool:
    """O espelho só responde leituras da tabela inteira (sem filtro), em qualquer ordem pela chave."""
    chave = TABELAS_ESPELHADAS.get(tabela)
    if chave is None:
        return False
    p = dict(params or {})
    if p.get("select") == "*":
        del p["select"]
    if not p:
        return True
    return p == {"order": f"{chave}.asc"}
