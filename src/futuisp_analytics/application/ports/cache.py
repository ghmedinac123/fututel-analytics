"""Puerto de caché clave-valor."""
from typing import Any, Protocol


class CachePort(Protocol):
    async def get(self, key: str) -> Any | None: ...

    async def set(self, key: str, value: Any, ttl: int | None = None) -> bool: ...

    async def clear_pattern(self, pattern: str) -> int: ...
