"""Score y nivel de riesgo vectorizados en Polars (paridad con ScoreCalculator)."""
from fractions import Fraction

import polars as pl

from futuisp_analytics.domain.services.reglas_pago import (
    PESOS,
    RIESGO_MINIMO,
    UMBRALES_RIESGO,
)
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

_TOTAL = pl.col("total_facturas")
_MAX_M = 20001  # m = 2 * centésimas + 1, con score <= 100

# Divisor 100 como columna: Polars convierte "/ literal" en "* (1/literal)",
# lo que introduce errores de 1 ulp frente a la división correctamente
# redondeada de Python. Con un divisor no literal la división es exacta.
_CIEN_POR_FILA = (_TOTAL * 0 + 100).cast(pl.Float64)


def _tabla_empates() -> pl.Series:
    """Dirección de redondeo de Python en empates exactos de centésima.

    Un empate es score = m/200 con m impar (score <= 100, así que m < 20000).
    ``round(p / t, 2)`` de Python decide según el valor binario exacto del
    float ``p / t``: sube si ese float queda por encima de m/200 y baja si
    queda por debajo (y, si es exacto, al par). ``Expr.round`` de Polars no replica esa decisión, así
    que se precalcula por m (exacto, con Fraction) y se consulta vectorizado.
    """
    sube = []
    for m in range(_MAX_M):
        if m % 2 == 0:
            sube.append(False)
            continue
        exacto, flotante = Fraction(m, 200), Fraction(m / 200)
        if flotante == exacto:  # empate binario exacto: mitad al par
            sube.append(((m - 1) // 2) % 2 == 1)
        else:
            sube.append(flotante > exacto)
    return pl.Series("sube", sube, dtype=pl.Boolean)


_EMPATES_SUBE = _tabla_empates()


def _expr_score() -> pl.Expr:
    puntos = (
        pl.col("facturas_optimas").cast(pl.Int64) * PESOS[PeriodoPago.OPTIMO]
        + pl.col("facturas_aceptables").cast(pl.Int64) * PESOS[PeriodoPago.ACEPTABLE]
        + pl.col("facturas_criticas").cast(pl.Int64) * PESOS[PeriodoPago.CRITICO]
        + pl.col("facturas_pendientes").cast(pl.Int64) * PESOS[PeriodoPago.PENDIENTE]
    )
    total = pl.when(_TOTAL == 0).then(1).otherwise(_TOTAL).cast(pl.Int64)
    # Aritmética entera exacta: centésimas = floor(100 * puntos / total).
    centesimas = (puntos * 100) // total
    resto2 = (puntos * 100 % total) * 2
    # Índice de empate m = 2 * centesimas + 1 (acotado; solo se usa si hay empate).
    m = (centesimas * 2 + 1).clip(0, _MAX_M - 1)
    sube_en_empate = pl.lit(_EMPATES_SUBE).gather(m)
    redondeado = (
        pl.when(resto2 > total)
        .then(centesimas + 1)
        .when((resto2 == total) & sube_en_empate)
        .then(centesimas + 1)
        .otherwise(centesimas)
    )
    return (
        pl.when(_TOTAL == 0)
        .then(0.0)
        .otherwise(redondeado.cast(pl.Float64) / _CIEN_POR_FILA)
        .cast(pl.Float64)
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
