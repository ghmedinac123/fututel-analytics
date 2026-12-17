"""Score y nivel de riesgo vectorizados en Polars (paridad con ScoreCalculator)."""
import polars as pl

from futuisp_analytics.domain.services.reglas_pago import (
    PESOS,
    RIESGO_MINIMO,
    UMBRALES_RIESGO,
)
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

_TOTAL = pl.col("total_facturas").cast(pl.Int64)

# Polars reescribe "x / literal" como "x * (1 / literal)" (error de 1 ulp frente
# a int / 100 de Python); con un divisor que no es literal la división es exacta.
_CIEN = (_TOTAL * 0 + 100).cast(pl.Float64)


def _expr_score() -> pl.Expr:
    puntos = (
        pl.col("facturas_optimas").cast(pl.Int64) * PESOS[PeriodoPago.OPTIMO]
        + pl.col("facturas_aceptables").cast(pl.Int64) * PESOS[PeriodoPago.ACEPTABLE]
        + pl.col("facturas_criticas").cast(pl.Int64) * PESOS[PeriodoPago.CRITICO]
        + pl.col("facturas_pendientes").cast(pl.Int64) * PESOS[PeriodoPago.PENDIENTE]
    )
    # Misma fórmula entera que reglas_pago.score_centesimas (half-up).
    total_seguro = pl.when(_TOTAL == 0).then(1).otherwise(_TOTAL)
    centesimas = (puntos * 200 + total_seguro) // (2 * total_seguro)
    return (
        pl.when(_TOTAL == 0)
        .then(0.0)
        .otherwise(centesimas.cast(pl.Float64) / _CIEN)
        .alias("score")
    )


def _expr_nivel(umbral_minimo: int) -> pl.Expr:
    score = pl.col("score")
    nivel = pl.when(_TOTAL < umbral_minimo).then(pl.lit("SIN_EVALUAR"))
    for minimo, etiqueta in UMBRALES_RIESGO:
        nivel = nivel.when(score >= minimo).then(pl.lit(etiqueta))
    return nivel.otherwise(pl.lit(RIESGO_MINIMO)).alias("nivel_riesgo")


def agregar_score(df: pl.DataFrame, umbral_minimo: int) -> pl.DataFrame:
    """Añade score, nivel_riesgo, facturas_puntuales y facturas_morosas."""
    return df.with_columns(_expr_score()).with_columns(
        _expr_nivel(umbral_minimo),
        pl.col("facturas_optimas").alias("facturas_puntuales"),
        (
            pl.col("facturas_aceptables")
            + pl.col("facturas_criticas")
            + pl.col("facturas_pendientes")
        ).alias("facturas_morosas"),
    )
