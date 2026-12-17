"""Decorador de CachePort con memo en proceso (resiliencia ante caída del caché)."""
import time
from collections import OrderedDict
from typing import Any, Callable

from futuisp_analytics.application.ports.cache import CachePort

_PREFIJO_MEMO = "ranking:snapshot:"
_MAX_ENTRADAS = 64


class CacheConMemo:
    """Guarda en memoria los snapshots del ranking y delega todo al caché interno.

    Si el caché interno falla (devuelve None/False) el memo evita recalcular
    el snapshot en cada petición. Acotado a 64 entradas (descarta la más antigua).
    """

    def __init__(
        self,
        cache: CachePort,
        ttl_memo: int = 300,
        reloj: Callable[[], float] = time.monotonic,
    ):
        self._cache = cache
        self._ttl_memo = ttl_memo
        self._reloj = reloj
        self._memo: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    async def get(self, key: str) -> Any | None:
        entrada = self._memo.get(key)
        if entrada is not None:
            expira, valor = entrada
            if self._reloj() < expira:
                return valor
            del self._memo[key]
        return await self._cache.get(key)

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        if key.startswith(_PREFIJO_MEMO):
            self._memo.pop(key, None)
            self._memo[key] = (self._reloj() + (ttl or self._ttl_memo), value)
            while len(self._memo) > _MAX_ENTRADAS:
                self._memo.popitem(last=False)
        return await self._cache.set(key, value, ttl=ttl)
