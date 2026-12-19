"""
Memória do servidor web no Linux (Render Free: 512 MB).

Cada pedido roda numa thread própria, e a glibc cria reservas de memória ("arenas") por thread.
O Python libera as cópias das tabelas ao fim do pedido, mas a glibc pode segurar esse espaço.
Aqui o servidor usa no máximo 2 arenas e, de tempos em tempos, devolve o que está livre.

Fora do Linux com glibc (Windows, macOS, Alpine) nada acontece.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("radar_imperatriz.memoria")

M_ARENA_MAX = -8  # malloc.h da glibc
ARENAS_MAXIMO = 2
INTERVALO_SEGUNDOS = 60.0

_trava = threading.Lock()
_ultima: Optional[float] = None


def _carregar_glibc() -> Any:
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None)
        libc.gnu_get_libc_version  # só existe na glibc
        libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
        libc.malloc_trim.argtypes = [ctypes.c_size_t]
        return libc
    except (OSError, AttributeError):
        return None


_LIBC = _carregar_glibc()


def limitar_arenas() -> bool:
    """Chamar ao subir, antes de criar threads."""
    if _LIBC is None:
        return False
    ok = bool(_LIBC.mallopt(M_ARENA_MAX, ARENAS_MAXIMO))
    logger.info("Limite de %d arenas de memória: %s", ARENAS_MAXIMO, "ligado" if ok else "recusado")
    return ok


def devolver_memoria() -> bool:
    """Devolve ao sistema a memória já livre, no máximo uma vez por intervalo."""
    global _ultima
    if _LIBC is None:
        return False
    with _trava:
        agora = time.monotonic()
        if _ultima is not None and agora - _ultima < INTERVALO_SEGUNDOS:
            return False
        _ultima = agora
    _LIBC.malloc_trim(0)
    return True
