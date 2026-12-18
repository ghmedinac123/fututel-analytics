"""Población, etiqueta a 60 días y fotos mensuales del dataset de churn."""
from datetime import date, timedelta

import polars as pl

from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.application.churn.variables import VARIABLES, construir_variables
from futuisp_analytics.domain.services.politica_cliente_estandar import PoliticaClienteEstandar
from futuisp_analytics.domain.value_objects.poblacion import Poblacion

HORIZONTE_DIAS = 60
VENTANA_FACTURA_DIAS = 45
ANTIGUEDAD_MINIMA_MESES = 3
MARGEN_RETIROS_DIAS = 15
INICIO_POR_DEFECTO = date(2024, 7, 1)

_ESQUEMA_AUX = {
    "ultima_emision": pl.Date,
    "deuda_vencida": pl.Float64,
    "total_facturas": pl.Int64,
    "pct_puntual_6m": pl.Float64,
}


def fecha_foto_prediccion(hoy: date) -> date:
    """Foto de predicción: día 1 del mes en curso, igual que las fotos de entrenamiento."""
    return hoy.replace(day=1)


def fotos_entrenables(
    hoy: date, inicio: date = INICIO_POR_DEFECTO, margen_dias: int = MARGEN_RETIROS_DIAS
) -> list[date]:
    """Días 1 desde `inicio` con horizonte de 60 días más margen (retiros tardíos) ya cerrado."""
    fotos: list[date] = []
    anio, mes = inicio.year, inicio.month
    while True:
        T = date(anio, mes, 1)
        if T + timedelta(days=HORIZONTE_DIAS + margen_dias) > hoy:
            return fotos
        fotos.append(T)
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)


def _poblacion(
    hechos: HechosChurn, T: date, poblacion: Poblacion, con_credito: bool
) -> pl.DataFrame:
    """Población en T con variables y `fr` (para etiquetar)."""
    cond = (
        (pl.col("ultima_emision") >= pl.lit(T - timedelta(days=VENTANA_FACTURA_DIAS)))
        & (pl.col("fr").is_null() | (pl.col("fr") >= pl.lit(T)))
        & (pl.col("antiguedad_meses") >= ANTIGUEDAD_MINIMA_MESES)
    )
    if poblacion.exige_plantilla_estandar:
        cond &= (pl.col("diapago") == PoliticaClienteEstandar.DIA_PAGO) & (
            pl.col("corteautomatico") == PoliticaClienteEstandar.DIAS_CORTE
        )
    if con_credito:
        cond &= pl.col("credito") == 0
    clientes = hechos.clientes.select("id", "fr", "diapago", "corteautomatico", "credito")
    return (
        construir_variables(hechos, T)
        .join(clientes, left_on="usuario_id", right_on="id", how="inner")
        .filter(cond)
        .drop("diapago", "corteautomatico", "credito")
        .with_columns(pl.lit(T).cast(pl.Date).alias("T"))
    )


def foto(
    hechos: HechosChurn, T: date, poblacion: Poblacion, con_credito: bool = False
) -> pl.DataFrame:
    """Variables en T de la población vigente; `con_credito` exige credito == 0."""
    return _poblacion(hechos, T, poblacion, con_credito).drop("fr")


def _con_etiqueta(df: pl.DataFrame, T: date) -> pl.DataFrame:
    """Añade y = 1 si el retiro cae en [T, T + 60 días); descarta `fr`."""
    fin = T + timedelta(days=HORIZONTE_DIAS)
    y = (pl.col("fr") >= pl.lit(T)) & (pl.col("fr") < pl.lit(fin))
    return df.with_columns(y.fill_null(False).cast(pl.Int8).alias("y")).drop("fr")


def construir_dataset(
    hechos: HechosChurn, fotos: list[date], poblacion: Poblacion = Poblacion.CON_GRACIA
) -> pl.DataFrame:
    """Concatena las fotos con su etiqueta `y`. No filtra por `credito` (no hay historial)."""
    partes = [_con_etiqueta(_poblacion(hechos, T, poblacion, False), T) for T in fotos]
    if not partes:
        return _vacio()
    return pl.concat(partes)


def foto_actual(
    hechos: HechosChurn, T: date, poblacion: Poblacion = Poblacion.CON_GRACIA
) -> pl.DataFrame:
    """Foto de predicción en `T`, sin etiqueta; excluye `credito` si la población lo pide."""
    return foto(hechos, T, poblacion, con_credito=poblacion.excluye_promesas)


def _vacio() -> pl.DataFrame:
    """DataFrame vacío con el esquema del dataset."""
    esquema = {"usuario_id": pl.Int64, **{v: pl.Float64 for v in VARIABLES}, **_ESQUEMA_AUX}
    return pl.DataFrame(schema={**esquema, "T": pl.Date, "y": pl.Int8})
