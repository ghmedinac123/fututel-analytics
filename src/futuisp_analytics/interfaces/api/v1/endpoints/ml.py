"""Endpoints de churn: lectura de predicciones precalculadas por el job `puntuar`."""
import logging
from collections.abc import Awaitable, Callable
from functools import lru_cache
from pathlib import Path as RutaFs

import polars as pl
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from futuisp_analytics.application.churn.consultas import ConsultasChurn, SinPredicciones
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.connection import get_db_session
from futuisp_analytics.infrastructure.ml.almacen_churn import AlmacenChurn
from futuisp_analytics.infrastructure.ml.hechos_churn import ExtractorHechosChurn
from futuisp_analytics.interfaces.api.v1.schemas.ml import (
    InfoModelo,
    ListaModelos,
    PrediccionUsuario,
    ResultadoBatch,
)

logger = logging.getLogger(__name__)

COMANDO_ENTRENAR = "docker compose --profile jobs run --rm churn-job entrenar"
DETALLE_SIN_PREDICCIONES = (
    "Predicciones de churn no disponibles: ejecuta el job `puntuar` "
    "(docker compose --profile jobs run --rm churn-job puntuar)"
)
DETALLE_SIN_MODELO = (
    "Modelo de churn no disponible: ejecuta el entrenamiento "
    f"(`{COMANDO_ENTRENAR}`)"
)
DETALLE_FUERA_DE_POBLACION = (
    "Cliente {id} fuera de la población evaluada "
    "(fuera de la población del modelo, con promesa de pago, <3 meses, "
    "sin facturación en 45 días o retirado)"
)
DETALLE_ERROR = "Error interno al consultar las predicciones de churn"
DESC_SOLO_ESTANDAR = (
    "Ignorado: lo que manda es cómo se puntuó (ver `solo_estandar` en /ml/model/info)"
)

router = APIRouter(
    prefix="/ml",
    tags=["Machine Learning - Predicción de Churn"],
    responses={500: {"description": "Error interno del servidor"}},
)


@lru_cache
def get_almacen() -> AlmacenChurn:
    """Dependencia: almacén de modelos y predicciones (singleton de proceso)."""
    return AlmacenChurn(RutaFs("models"))


def get_consultas(
    session: AsyncSession = Depends(get_db_session),
    almacen: AlmacenChurn = Depends(get_almacen),
) -> ConsultasChurn:
    """Dependencia: consultas de churn; los contactos se leen de la réplica."""
    contactos: Callable[[list[int]], Awaitable[pl.DataFrame]] = ExtractorHechosChurn(
        session
    ).contactos
    return ConsultasChurn(almacen, contactos)


def get_consultas_modelo(almacen: AlmacenChurn = Depends(get_almacen)) -> ConsultasChurn:
    """Dependencia: consultas de metadata del modelo, sin acceso a la BD."""
    return ConsultasChurn(almacen)


def _sin_datos(detalle: str) -> HTTPException:
    return HTTPException(status_code=503, detail=detalle)


def _error_interno(contexto: str) -> HTTPException:
    logger.error("Error en %s", contexto, exc_info=True)
    return HTTPException(status_code=500, detail=DETALLE_ERROR)


@router.post("/train/churn", status_code=410)
async def entrenar_modelo_churn():
    """Retirado: el entrenamiento se ejecuta como job, no por API."""
    raise HTTPException(
        status_code=410,
        detail=f"El entrenamiento por API fue retirado. Ejecuta: `{COMANDO_ENTRENAR}`",
    )


@router.get("/model/info", response_model=InfoModelo)
async def obtener_info_modelo(consultas: ConsultasChurn = Depends(get_consultas_modelo)):
    """Información del modelo vigente."""
    try:
        return consultas.info()
    except SinPredicciones:
        raise _sin_datos(DETALLE_SIN_MODELO)
    except Exception:
        raise _error_interno("info del modelo")


@router.get("/model/list", response_model=ListaModelos)
async def listar_modelos(consultas: ConsultasChurn = Depends(get_consultas_modelo)):
    """Lista las versiones de modelo guardadas."""
    try:
        return consultas.listar()
    except SinPredicciones:
        raise _sin_datos(DETALLE_SIN_MODELO)
    except Exception:
        raise _error_interno("listado de modelos")


@router.get("/predict/churn/batch", response_model=ResultadoBatch)
async def predecir_churn_batch(
    riesgo_minimo: float | None = Query(
        None, ge=0, le=100, description="Umbral (%); por defecto el nivel MEDIO del modelo"
    ),
    limit: int | None = Query(None, ge=1, le=1000),
    solo_estandar: bool = Query(True, description=DESC_SOLO_ESTANDAR),
    poblacion: Poblacion | None = Query(
        None,
        description="Ignorado: la población la fija el modelo; ver `poblacion` en /ml/model/info",
    ),
    consultas: ConsultasChurn = Depends(get_consultas),
):
    """Clientes en riesgo según las últimas predicciones, de mayor a menor probabilidad."""
    try:
        return await consultas.batch(riesgo_minimo, limit)
    except SinPredicciones:
        raise _sin_datos(DETALLE_SIN_PREDICCIONES)
    except Exception:
        raise _error_interno("predicción batch")


@router.get("/predict/churn/{usuario_id}", response_model=PrediccionUsuario)
async def predecir_churn_usuario(
    usuario_id: int = Path(..., gt=0),
    consultas: ConsultasChurn = Depends(get_consultas),
):
    """Predicción individual de churn con su explicación."""
    try:
        resultado = await consultas.usuario(usuario_id)
    except SinPredicciones:
        raise _sin_datos(DETALLE_SIN_PREDICCIONES)
    except Exception:
        raise _error_interno(f"predicción del usuario {usuario_id}")
    if resultado is None:
        raise HTTPException(
            status_code=404, detail=DETALLE_FUERA_DE_POBLACION.format(id=usuario_id)
        )
    return resultado
