"""Puntuación de la cartera: probabilidad, nivel, métricas de cartera y explicación."""
import json

import numpy as np
import polars as pl

from futuisp_analytics.application.churn.entrenamiento import ModeloChurn
from futuisp_analytics.application.churn.explicacion import contribuciones, factores


def puntuar(
    modelo: ModeloChurn, umbrales: dict[str, float], foto_df: pl.DataFrame
) -> pl.DataFrame:
    """Puntúa la foto actual; ordena de mayor a menor probabilidad.

    `factores` se calcula sobre todas las variables accionables (excluye mes y zona), por lo
    que no es necesariamente un subconjunto de `shap_json` (top 3 por magnitud, todas incluidas).
    """
    probabilidad = modelo.predecir(foto_df) if not foto_df.is_empty() else np.empty(0)
    filas = contribuciones(modelo, foto_df)
    return (
        foto_df.with_columns(
            pl.Series("probabilidad", probabilidad, dtype=pl.Float64),
            pl.Series("shap_json", [_json(f[:3]) for f in filas], dtype=pl.Utf8),
            pl.Series("factores", [factores(f) for f in filas], dtype=pl.List(pl.Utf8)),
        )
        .with_columns(
            _nivel(umbrales).alias("nivel"),
            pl.col("facturas_vencidas").fill_null(0).round(0).cast(pl.Int64)
            .alias("facturas_pendientes"),
            pl.col("deuda_vencida").alias("deuda_total"),
            pl.col("promedio_dias_pago_6m").fill_null(0.0).alias("promedio_dias_pago"),
            pl.col("pct_puntual_6m").alias("pagos_puntuales"),
        )
        .select(
            "usuario_id", "probabilidad", "nivel", "facturas_pendientes", "deuda_total",
            "promedio_dias_pago", "pagos_puntuales", "total_facturas", "factores", "shap_json",
        )
        .sort("probabilidad", descending=True)
    )


def _json(fila: list[dict]) -> str:
    return json.dumps(fila, ensure_ascii=False, allow_nan=False)


def _nivel(umbrales: dict[str, float]) -> pl.Expr:
    """Misma regla que `evaluacion.nivel`, vectorizada."""
    p = pl.col("probabilidad")
    return (
        pl.when(p >= umbrales["CRÍTICO"]).then(pl.lit("CRÍTICO"))
        .when(p >= umbrales["ALTO"]).then(pl.lit("ALTO"))
        .when(p >= umbrales["MEDIO"]).then(pl.lit("MEDIO"))
        .otherwise(pl.lit("BAJO"))
    )
