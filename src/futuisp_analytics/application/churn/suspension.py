"""Días de suspensión vectorizados: réplica en Polars de `reglas_pago`.

Requiere las columnas `emitido`, `vencimiento`, `diapago` y `corteautomatico`.
La paridad con `reglas_pago.dias_suspension_de_fechas` está cubierta por pruebas.
"""
import polars as pl

from futuisp_analytics.domain.services.reglas_pago import (
    DIA_CORTE_DEFECTO,
    DIA_PAGO_DEFECTO,
    VENCIMIENTO_MAX_DIAS,
)


def _dif_vencimiento() -> pl.Expr:
    return (pl.col("vencimiento") - pl.col("emitido")).dt.total_days()


def expr_respaldo_vencimiento() -> pl.Expr:
    """Verdadero cuando el vencimiento no es válido (nulo o fuera de 0..31 días)."""
    dif = _dif_vencimiento()
    return (dif.is_null() | (dif < 0) | (dif > VENCIMIENTO_MAX_DIAS)).fill_null(True)


def expr_dias_suspension() -> pl.Expr:
    """`dias_susp` (Int64): desfase de vencimiento más días de corte automático."""
    diapago = (
        pl.when(pl.col("diapago").is_null() | (pl.col("diapago") <= 0))
        .then(pl.lit(DIA_PAGO_DEFECTO, pl.Int64))
        .otherwise(pl.col("diapago"))
    )
    dias_mes = pl.col("emitido").dt.month_end().dt.day().cast(pl.Int64)
    dia_emision = pl.col("emitido").dt.day().cast(pl.Int64)
    respaldo = (
        pl.min_horizontal(diapago, dias_mes) - dia_emision
    ).clip(lower_bound=0)
    desfase = pl.when(expr_respaldo_vencimiento()).then(respaldo).otherwise(_dif_vencimiento())
    corte = pl.col("corteautomatico").fill_null(DIA_CORTE_DEFECTO)
    return (desfase + corte).cast(pl.Int64).alias("dias_susp")
