"""Jobs de churn: entrenar con la historia completa y puntuar la cartera vigente."""
import logging
from datetime import date, datetime, timezone
from typing import Protocol

import polars as pl

from futuisp_analytics.application.churn.calidad import depurar, validar
from futuisp_analytics.application.churn.dataset import (
    construir_dataset,
    fecha_foto_prediccion,
    foto_actual,
    fotos_entrenables,
)
from futuisp_analytics.application.churn.entrenamiento import (
    ModeloChurn,
    ResultadoEntrenamientoChurn,
    entrenar as entrenar_modelo,
)
from futuisp_analytics.application.churn.hechos import FuenteHechosChurn, HechosChurn
from futuisp_analytics.application.churn.puntuacion import puntuar as puntuar_foto

logger = logging.getLogger(__name__)


class SinModeloActual(Exception):
    """No hay un modelo promovido con el que puntuar."""


class AlmacenModelos(Protocol):
    """Puerto: persistencia de modelos y predicciones."""

    def guardar_modelo(
        self,
        version: str,
        resultado: ResultadoEntrenamientoChurn,
        dataset: pl.DataFrame,
        calidad: dict,
        depuracion: dict,
        solo_estandar: bool,
    ) -> None: ...

    def cargar_actual(self) -> tuple[ModeloChurn, dict] | None: ...

    def guardar_predicciones(self, df: pl.DataFrame, fecha: date, version: str) -> None: ...


def _version_nueva() -> str:
    return datetime.now(timezone.utc).strftime("churn_%Y%m%d_%H%M%S")


def _puntuar_hechos(
    hechos: HechosChurn,
    modelo: ModeloChurn,
    umbrales: dict[str, float],
    version: str,
    almacen: AlmacenModelos,
    hoy: date,
    solo_estandar: bool,
) -> dict:
    """Puntúa la foto del día 1 del mes de `hoy` con hechos ya depurados y guarda el resultado."""
    T = fecha_foto_prediccion(hoy)
    predicciones = puntuar_foto(modelo, umbrales, foto_actual(hechos, T, solo_estandar))
    almacen.guardar_predicciones(predicciones, T, version)
    por_nivel = predicciones.group_by("nivel").len().sort("nivel")
    return {
        "version": version,
        "fecha": T.isoformat(),
        "filas": predicciones.height,
        "por_nivel": {nivel: n for nivel, n in por_nivel.iter_rows()},
    }


async def entrenar(
    fuente: FuenteHechosChurn,
    almacen: AlmacenModelos,
    hoy: date,
    solo_estandar: bool = True,
    optuna_trials: int = 0,
    n_jobs: int = 2,
    min_filas: int = 50_000,
    version: str | None = None,
) -> dict:
    """Entrena, guarda la versión y, si fue promovida, genera las predicciones de `hoy`.

    Propaga DatasetInvalido sin guardar nada.
    """
    hechos, depuracion = depurar(await fuente.extraer())
    dataset = construir_dataset(hechos, fotos_entrenables(hoy), solo_estandar)
    calidad = validar(dataset, min_filas=min_filas)
    resultado = entrenar_modelo(dataset, n_jobs=n_jobs, optuna_trials=optuna_trials)
    version = version or _version_nueva()
    almacen.guardar_modelo(version, resultado, dataset, calidad, depuracion, solo_estandar)
    resumen = {
        "version": version,
        "promovido": resultado.promovido,
        "motivo": resultado.motivo,
        "metricas": resultado.metricas_modelo,
        "baseline": resultado.metricas_baseline,
        "regla_vieja": resultado.metricas_regla_vieja,
        "calidad": calidad,
        "depuracion": depuracion,
    }
    if resultado.promovido:
        resumen["predicciones"] = _puntuar_hechos(
            hechos, resultado.modelo, resultado.umbrales, version, almacen, hoy, solo_estandar
        )
    return resumen


async def puntuar(
    fuente: FuenteHechosChurn,
    almacen: AlmacenModelos,
    hoy: date,
    solo_estandar: bool = True,
) -> dict:
    """Puntúa la cartera del mes de `hoy` con el modelo vigente.

    Usa `solo_estandar` del modelo; si `solo_estandar` difiere, avisa y gana el del modelo.
    """
    actual = almacen.cargar_actual()
    if actual is None:
        raise SinModeloActual("No hay modelo actual; ejecuta primero el entrenamiento")
    modelo, meta = actual
    del_modelo = meta["solo_estandar"]
    if solo_estandar != del_modelo:
        logger.warning(
            "solo_estandar=%s ignorado: el modelo %s se entrenó con solo_estandar=%s",
            solo_estandar, meta["version"], del_modelo,
        )
    hechos, _ = depurar(await fuente.extraer())
    return _puntuar_hechos(
        hechos, modelo, meta["umbrales"], meta["version"], almacen, hoy, del_modelo
    )
