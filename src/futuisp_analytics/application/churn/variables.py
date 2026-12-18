"""Variables point-in-time del churn: solo usan hechos con fecha anterior a T."""
from datetime import date

import polars as pl

from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.application.churn.suspension import expr_dias_suspension
from futuisp_analytics.domain.services.reglas_pago import DIAS_OPTIMO

VARIABLES: tuple[str, ...] = (
    "facturas_vencidas",
    "deuda_vencida_ratio",
    "dias_sin_pago",
    "pagos_puntuales_3m",
    "pagos_puntuales_6m",
    "pagos_tardios_3m",
    "pagos_tardios_6m",
    "promedio_dias_pago_6m",
    "tendencia_dias_pago",
    "monto_promedio_6m",
    "ratio_ultimo_monto",
    "antiguedad_meses",
    "tickets_30d",
    "tickets_90d",
    "mes",
    "zona",
)

_DIAS_MES = 30
_V3, _V6 = 3 * _DIAS_MES, 6 * _DIAS_MES


def _facturas_a_t(hechos: HechosChurn, T: date) -> pl.DataFrame:
    """Facturas emitidas antes de T con el estado de pago visto desde T."""
    clientes = hechos.clientes.select(
        pl.col("id").alias("idcliente"),
        "diapago",
        "corteautomatico",
        pl.col("zona").cast(pl.Float64),
    )
    pagado = pl.col("fp").is_not_null() & (pl.col("fp") < T)
    return (
        hechos.facturas.filter(pl.col("emitido") < T)
        .join(clientes, on="idcliente", how="inner")
        .with_columns(expr_dias_suspension())
        .with_columns(
            pagado.alias("pagado"),
            (pl.lit(T) - pl.col("emitido")).dt.total_days().alias("edad"),
        )
        .with_columns(
            pl.when(pl.col("pagado"))
            .then((pl.col("fp") - pl.col("emitido")).dt.total_days())
            .otherwise(None)
            .alias("dias"),
            (~pl.col("pagado") & (pl.col("edad") > pl.col("dias_susp"))).alias("vencida"),
            (pl.col("edad") <= _V3).alias("en3"),
            (pl.col("edad") <= _V6).alias("en6"),
        )
    )


def _tickets(hechos: HechosChurn, T: date) -> pl.DataFrame:
    """Tickets por cliente en las ventanas de 30 y 90 días previos a T."""
    edad = (pl.lit(T) - pl.col("fecha")).dt.total_days()
    return (
        hechos.soporte.filter(pl.col("fecha") < T)
        .group_by(pl.col("idcliente"))
        .agg(
            (edad <= 30).sum().cast(pl.Float64).alias("tickets_30d"),
            (edad <= 90).sum().cast(pl.Float64).alias("tickets_90d"),
        )
    )


def construir_variables(hechos: HechosChurn, T: date) -> pl.DataFrame:
    """Una fila por cliente con facturas previas a T: variables y auxiliares."""
    f = _facturas_a_t(hechos, T)
    puntual = (
        pl.col("pagado")
        & (pl.col("dias") < DIAS_OPTIMO)
        & (pl.col("dias") <= pl.col("dias_susp"))
    )
    tardio = pl.col("pagado") & (pl.col("dias") > pl.col("dias_susp"))
    dias_3m = pl.col("dias").filter(pl.col("en3")).mean()
    dias_3a6m = pl.col("dias").filter(pl.col("en6") & ~pl.col("en3")).mean()

    agg = f.group_by("idcliente").agg(
        pl.col("zona").first(),
        pl.len().alias("total_facturas"),
        pl.col("emitido").max().alias("ultima_emision"),
        pl.col("emitido").min().alias("primera_emision"),
        pl.col("total").sort_by(["emitido", "total"]).last().alias("ultimo_monto"),
        pl.col("vencida").sum().cast(pl.Float64).alias("facturas_vencidas"),
        pl.col("total").filter(pl.col("vencida")).sum().cast(pl.Float64).alias("deuda_vencida"),
        pl.col("fp").filter(pl.col("pagado")).max().alias("ultimo_pago"),
        puntual.filter(pl.col("en3")).sum().cast(pl.Float64).alias("pagos_puntuales_3m"),
        puntual.filter(pl.col("en6")).sum().cast(pl.Float64).alias("pagos_puntuales_6m"),
        tardio.filter(pl.col("en3")).sum().cast(pl.Float64).alias("pagos_tardios_3m"),
        tardio.filter(pl.col("en6")).sum().cast(pl.Float64).alias("pagos_tardios_6m"),
        pl.col("dias").filter(pl.col("en6")).mean().alias("promedio_dias_pago_6m"),
        (dias_3m - dias_3a6m).alias("tendencia_dias_pago"),
        pl.col("total").filter(pl.col("en6")).mean().alias("monto_promedio_6m"),
        pl.col("en6").sum().alias("facturas_6m"),
    )
    monto = pl.col("monto_promedio_6m")
    return (
        agg.join(_tickets(hechos, T), on="idcliente", how="left")
        .with_columns(
            pl.col("tickets_30d").fill_null(0.0),
            pl.col("tickets_90d").fill_null(0.0),
            pl.when(monto.is_null() | (monto == 0))
            .then(0.0)
            .otherwise(pl.col("deuda_vencida") / monto)
            .alias("deuda_vencida_ratio"),
            (pl.col("ultimo_monto") / monto).alias("ratio_ultimo_monto"),
            pl.coalesce(
                (pl.lit(T) - pl.col("ultimo_pago")).dt.total_days(),
                (pl.lit(T) - pl.col("primera_emision")).dt.total_days(),
            )
            .cast(pl.Float64)
            .alias("dias_sin_pago"),
            ((pl.lit(T) - pl.col("primera_emision")).dt.total_days() / _DIAS_MES).alias(
                "antiguedad_meses"
            ),
            pl.lit(float(T.month)).alias("mes"),
            pl.when(pl.col("facturas_6m") > 0)
            .then(pl.col("pagos_puntuales_6m") / pl.col("facturas_6m") * 100)
            .otherwise(0.0)
            .alias("pct_puntual_6m"),
        )
        .rename({"idcliente": "usuario_id"})
        .select(
            "usuario_id",
            *VARIABLES,
            "ultima_emision",
            "deuda_vencida",
            pl.col("total_facturas").cast(pl.Int64),
            "pct_puntual_6m",
        )
        .sort("usuario_id")
    )
