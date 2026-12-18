"""Depuración de hechos brutos y validación de calidad del dataset de churn."""
import logging
from dataclasses import replace

import polars as pl

from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.application.churn.suspension import expr_respaldo_vencimiento

logger = logging.getLogger(__name__)

DIAS_GRACIA_POST_RETIRO = 45


class DatasetInvalido(Exception):
    """El dataset no cumple los mínimos de calidad para entrenar."""


def _sin_fecha_emision(facturas: pl.DataFrame) -> tuple[pl.DataFrame, int]:
    validas = facturas.filter(pl.col("emitido").is_not_null())
    return validas, facturas.height - validas.height


def _excluir_clientes(hechos: HechosChurn, ids: pl.Series) -> HechosChurn:
    """Quita clientes y, con ellos, sus facturas y tickets (sin huérfanos)."""
    return replace(
        hechos,
        clientes=hechos.clientes.filter(~pl.col("id").is_in(ids.implode())),
        facturas=hechos.facturas.filter(~pl.col("idcliente").is_in(ids.implode())),
        soporte=hechos.soporte.filter(~pl.col("idcliente").is_in(ids.implode())),
    )


def _sin_facturas_post_retiro(hechos: HechosChurn) -> tuple[HechosChurn, int]:
    fr = hechos.clientes.select(pl.col("id").alias("idcliente"), "fr")
    con_fr = hechos.facturas.join(fr, on="idcliente", how="left")
    post = pl.col("fr").is_not_null() & (
        pl.col("emitido") > pl.col("fr") + pl.duration(days=DIAS_GRACIA_POST_RETIRO)
    )
    validas = con_fr.filter(~post).select(hechos.facturas.columns)
    return replace(hechos, facturas=validas), hechos.facturas.height - validas.height


def depurar(hechos: HechosChurn) -> tuple[HechosChurn, dict[str, int]]:
    """Aplica las reglas de depuración y devuelve hechos limpios y conteos.

    Orden: facturas_sin_fecha, retirados_sin_fecha, reactivados (solo conteo),
    facturas_post_retiro (emitido > fr + 45 días), retirados_sin_facturas;
    vencimientos_respaldo solo cuenta las facturas con vencimiento inválido.
    """
    facturas, sin_fecha = _sin_fecha_emision(hechos.facturas)
    actual = replace(hechos, facturas=facturas)

    retirado = pl.col("estado") == "RETIRADO"
    ids_sin_fr = actual.clientes.filter(retirado & pl.col("fr").is_null())["id"]
    actual = _excluir_clientes(actual, ids_sin_fr)

    reactivados = actual.clientes.filter(
        ~retirado & pl.col("fecha_retirado_cruda").is_not_null()
    ).height

    actual, post_retiro = _sin_facturas_post_retiro(actual)

    con_facturas = actual.facturas["idcliente"].unique()
    ids_sin_fact = actual.clientes.filter(
        retirado & ~pl.col("id").is_in(con_facturas.implode())
    )["id"]
    actual = _excluir_clientes(actual, ids_sin_fact)

    respaldos = actual.facturas.select(expr_respaldo_vencimiento().sum()).item()

    conteos = {
        "facturas_sin_fecha": sin_fecha,
        "retirados_sin_fecha": ids_sin_fr.len(),
        "reactivados": reactivados,
        "facturas_post_retiro": post_retiro,
        "retirados_sin_facturas": ids_sin_fact.len(),
        "vencimientos_respaldo": int(respaldos or 0),
    }
    logger.info("Depuración de hechos: %s", conteos)
    return actual, conteos


def validar(
    dataset: pl.DataFrame,
    min_filas: int = 50_000,
    tasa_min: float = 0.005,
    tasa_max: float = 0.15,
) -> dict:
    """Valida volumen, tasa de positivos y positivos por foto; devuelve métricas."""
    filas = dataset.height
    if filas < min_filas:
        raise DatasetInvalido(f"Dataset con pocas filas: {filas} < {min_filas}")

    por_foto = dataset.group_by("T").agg(pl.col("y").sum().alias("n")).sort("T")
    positivos_por_foto = {t.isoformat(): int(n) for t, n in por_foto.iter_rows()}
    positivos = sum(positivos_por_foto.values())
    tasa = positivos / filas if filas else 0.0

    if not tasa_min <= tasa <= tasa_max:
        raise DatasetInvalido(
            f"La tasa de positivos está fuera de rango: {tasa:.4f} "
            f"(esperado entre {tasa_min} y {tasa_max})"
        )
    vacias = [t for t, n in positivos_por_foto.items() if n == 0]
    if vacias:
        raise DatasetInvalido(f"Fotos sin positivos: {', '.join(vacias)}")

    return {
        "filas": filas,
        "fotos": len(positivos_por_foto),
        "positivos": positivos,
        "tasa": tasa,
        "positivos_por_foto": positivos_por_foto,
    }
