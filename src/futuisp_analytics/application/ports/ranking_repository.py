"""Puerto del repositorio de ranking."""
from typing import Protocol

import polars as pl


class RankingRepository(Protocol):
    """Provee los contadores de facturas por usuario para el ranking.

    Sin filas → DataFrame vacío sin columnas.
    """

    async def obtener_contadores(
        self, buscar: str | None, solo_estandar: bool, umbral: int
    ) -> pl.DataFrame: ...
