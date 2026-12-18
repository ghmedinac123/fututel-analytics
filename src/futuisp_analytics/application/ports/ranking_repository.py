"""Puerto del repositorio de ranking."""
from typing import Protocol

import polars as pl

from futuisp_analytics.domain.value_objects.poblacion import Poblacion


class RankingRepository(Protocol):
    """Provee los contadores de facturas por usuario para el ranking.

    Sin filas → DataFrame vacío sin columnas.
    """

    async def obtener_contadores(
        self, buscar: str | None, poblacion: Poblacion, umbral: int
    ) -> pl.DataFrame: ...
