"""Implementación SQL del repositorio de ranking."""
import polars as pl
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.dataframe import resultado_a_dataframe
from futuisp_analytics.infrastructure.database.queries.ranking import (
    construir_query_ranking,
)

_CONTADORES = (
    "total_facturas",
    "facturas_optimas",
    "facturas_aceptables",
    "facturas_criticas",
    "facturas_pendientes",
)


class RankingRepositoryImpl:
    """Obtiene contadores de facturas por usuario (historial completo)."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def obtener_contadores(
        self, buscar: str | None, poblacion: Poblacion, umbral: int
    ) -> pl.DataFrame:
        sql, params = construir_query_ranking(buscar, poblacion)
        params["umbral"] = umbral
        result = await self.session.execute(text(sql), params)
        df = resultado_a_dataframe(result)
        if df.height == 0:
            return pl.DataFrame()

        return df.with_columns(
            pl.col("cedula").fill_null("Sin cédula"),
            pl.when(pl.col("movil").is_not_null() & (pl.col("movil") != ""))
            .then(pl.col("movil"))
            .when(pl.col("telefono").is_not_null() & (pl.col("telefono") != ""))
            .then(pl.col("telefono"))
            .otherwise(pl.lit("Sin teléfono"))
            .alias("telefono"),
            pl.col("correo").fill_null("Sin correo"),
            pl.col("direccion").fill_null("Sin dirección"),
            pl.col("dias_mora_promedio").cast(pl.Float64).fill_null(0).round(1),
            *[pl.col(c).cast(pl.Int64) for c in _CONTADORES],
        )
