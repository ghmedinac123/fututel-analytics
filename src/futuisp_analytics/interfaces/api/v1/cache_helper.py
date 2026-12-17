"""Helper único de caché de lectura para los endpoints."""
from collections.abc import Awaitable, Callable
from typing import Any

from futuisp_analytics.application.ports.cache import CachePort


async def cacheado(
    cache: CachePort,
    key: str,
    ttl: int,
    calcular: Callable[[], Awaitable[Any]],
) -> Any:
    """Devuelve el valor cacheado (si `is not None`); si no, lo calcula y lo guarda."""
    valor = await cache.get(key)
    if valor is not None:
        return valor
    valor = await calcular()
    await cache.set(key, valor, ttl=ttl)
    return valor
