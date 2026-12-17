"""Caso de uso: ranking global de usuarios servido desde un snapshot cacheado."""
import asyncio
from typing import Any, Dict

from futuisp_analytics.application.ports.cache import CachePort
from futuisp_analytics.application.ports.ranking_repository import RankingRepository
from futuisp_analytics.application.services.scoring_polars import agregar_score

_COLUMNAS_SALIDA = [
    "usuario_id", "nombre", "cedula", "telefono", "correo", "direccion", "estado",
    "score", "nivel_riesgo", "total_facturas", "facturas_puntuales",
    "facturas_morosas", "dias_mora_promedio",
]
_TTL_SNAPSHOT = 300
_MAX_POR_PAGINA = 100
_NIVELES = ("CRITICO", "ALTO", "MEDIO", "BAJO")

_locks: dict[str, asyncio.Lock] = {}


def _normalizar(buscar: str | None) -> str | None:
    return (buscar or "").strip() or None


def clave_snapshot(buscar: str | None, solo_estandar: bool) -> str:
    buscar = _normalizar(buscar)
    parte = buscar.lower() if buscar else "all"
    return f"ranking:snapshot:{parte}:std{1 if solo_estandar else 0}"


class ObtenerRankingGlobal:
    """Ranking paginado y estadísticas globales sobre un snapshot cacheado."""

    def __init__(self, repo: RankingRepository, cache: CachePort, umbral_minimo: int):
        self.repo = repo
        self.cache = cache
        self.umbral_minimo = umbral_minimo

    async def snapshot(self, buscar: str | None, solo_estandar: bool) -> list[dict]:
        """Usuarios con score, ordenados de peor a mejor (score asc, id asc)."""
        buscar = _normalizar(buscar)
        key = clave_snapshot(buscar, solo_estandar)
        cached = await self.cache.get(key)
        if cached is not None:
            return cached
        if buscar is not None:
            # Consulta filtrada y barata: sin lock (mantiene _locks acotado).
            return await self._calcular(key, buscar, solo_estandar)

        lock = _locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = await self.cache.get(key)
            if cached is not None:
                return cached
            return await self._calcular(key, None, solo_estandar)

    async def _calcular(
        self, key: str, buscar: str | None, solo_estandar: bool
    ) -> list[dict]:
        df = await self.repo.obtener_contadores(buscar, solo_estandar, self.umbral_minimo)
        if df.height == 0:
            filas: list[dict] = []
        else:
            filas = (
                agregar_score(df, self.umbral_minimo)
                .select(_COLUMNAS_SALIDA)
                .sort(["score", "usuario_id"])
                .to_dicts()
            )
        await self.cache.set(key, filas, ttl=_TTL_SNAPSHOT)
        return filas

    async def execute(
        self,
        pagina: int = 1,
        por_pagina: int = 50,
        orden: str = "peor",
        buscar: str | None = None,
        nivel_riesgo: str | None = None,
        solo_estandar: bool = True,
    ) -> Dict[str, Any]:
        pagina = max(1, pagina)
        por_pagina = min(_MAX_POR_PAGINA, max(1, por_pagina))
        buscar = _normalizar(buscar)
        filas = await self.snapshot(buscar, solo_estandar)

        if nivel_riesgo:
            nivel = nivel_riesgo.upper()
            filas = [u for u in filas if u["nivel_riesgo"] == nivel]
        if orden == "mejor":
            filas = sorted(filas, key=lambda u: (-u["score"], u["usuario_id"]))

        total = len(filas)
        inicio = (pagina - 1) * por_pagina
        return {
            "pagina": pagina,
            "por_pagina": por_pagina,
            "total_usuarios": total,
            "total_paginas": (total + por_pagina - 1) // por_pagina,
            "orden": orden,
            "filtros": {
                "buscar": buscar,
                "nivel_riesgo": nivel_riesgo,
                "solo_estandar": solo_estandar,
            },
            "usuarios": filas[inicio:inicio + por_pagina],
        }

    async def estadisticas(self, solo_estandar: bool) -> Dict[str, Any]:
        usuarios = await self.snapshot(None, solo_estandar)
        return {
            "solo_estandar": solo_estandar,
            "total_usuarios": len(usuarios),
            "por_nivel_riesgo": {
                n: sum(1 for u in usuarios if u["nivel_riesgo"] == n) for n in _NIVELES
            },
            "score_promedio_general": (
                round(sum(u["score"] for u in usuarios) / len(usuarios), 1)
                if usuarios else 0
            ),
            "facturas_totales": sum(u["total_facturas"] for u in usuarios),
            "facturas_puntuales": sum(u["facturas_puntuales"] for u in usuarios),
            "facturas_morosas": sum(u["facturas_morosas"] for u in usuarios),
        }
