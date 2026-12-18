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
from futuisp_analytics.domain.value_objects.poblacion import Poblacion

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
        poblacion: Poblacion,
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
    poblacion: Poblacion,
) -> dict:
    """Puntúa la foto del día 1 del mes de `hoy` con hechos ya depurados y guarda el resultado."""
    T = fecha_foto_prediccion(hoy)
    predicciones = puntuar_foto(modelo, umbrales, foto_actual(hechos, T, poblacion))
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
    poblacion: Poblacion = Poblacion.CON_GRACIA,
    optuna_trials: int = 0,
    n_jobs: int = 2,
    min_filas: int = 50_000,
    version: str | None = None,
) -> dict:
    """Entrena, guarda la versión y, si fue promovida, genera las predicciones de `hoy`.

    Propaga DatasetInvalido sin guardar nada.
    """
    hechos, depuracion = depurar(await fuente.extraer())
    dataset = construir_dataset(hechos, fotos_entrenables(hoy), poblacion)
    calidad = validar(dataset, min_filas=min_filas)
    resultado = entrenar_modelo(dataset, n_jobs=n_jobs, optuna_trials=optuna_trials)
    version = version or _version_nueva()
    almacen.guardar_modelo(version, resultado, dataset, calidad, depuracion, poblacion)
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
            hechos, resultado.modelo, resultado.umbrales, version, almacen, hoy, poblacion
        )
    return resumen


def poblacion_de_metadata(meta: dict) -> Poblacion:
    """Población con la que se entrenó un modelo; los modelos antiguos solo traen `solo_estandar`."""
    if meta.get("poblacion") is not None:
        return Poblacion(meta["poblacion"])
    if meta.get("solo_estandar") is not None:
        return Poblacion.resolver(None, meta["solo_estandar"])
    return Poblacion.ESTANDAR


async def puntuar(
    fuente: FuenteHechosChurn,
    almacen: AlmacenModelos,
    hoy: date,
    poblacion: Poblacion | None = None,
) -> dict:
    """Puntúa la cartera del mes de `hoy` con el modelo vigente.

    Usa la población del modelo; si `poblacion` se pide y difiere, avisa y gana la del modelo.
    """
    actual = almacen.cargar_actual()
    if actual is None:
        raise SinModeloActual("No hay modelo actual; ejecuta primero el entrenamiento")
    modelo, meta = actual
    del_modelo = poblacion_de_metadata(meta)
    if poblacion is not None and poblacion is not del_modelo:
        logger.warning(
            "poblacion=%s ignorada: el modelo %s se entrenó con poblacion=%s",
            poblacion.value, meta["version"], del_modelo.value,
        )
    hechos, _ = depurar(await fuente.extraer())
    return _puntuar_hechos(
        hechos, modelo, meta["umbrales"], meta["version"], almacen, hoy, del_modelo
    )
