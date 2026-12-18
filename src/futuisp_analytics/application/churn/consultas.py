"""Consultas de solo lectura sobre las predicciones de churn precalculadas."""
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

import polars as pl

from futuisp_analytics.application.churn.evaluacion import RECOMENDACIONES
from futuisp_analytics.application.churn.poblacion_modelo import poblacion_de_metadata
from futuisp_analytics.domain.value_objects.poblacion import Poblacion

logger = logging.getLogger(__name__)

CONTACTO_VACIO = {
    "nombre": "Sin nombre",
    "telefono": "Sin teléfono",
    "correo": "Sin correo",
    "direccion": "Sin dirección",
}
_METRICAS_HEREDADAS = (
    "test_accuracy", "test_precision", "test_recall", "test_f1", "test_roc_auc", "cv_roc_auc",
)
_METRICAS_NUEVAS = ("pr_auc", "precision_at_k", "lift_decil", "brier")


class SinPredicciones(Exception):
    """No hay predicciones o modelo vigente de los que leer."""


_ERRORES_LECTURA = (OSError, ValueError, KeyError, pl.exceptions.PolarsError)


def _leer[T](lectura: Callable[[], T]) -> T:
    """Ejecuta una lectura del almacén; archivos ausentes o corruptos equivalen a no haber datos."""
    try:
        return lectura()
    except _ERRORES_LECTURA as error:
        logger.error("Lectura del almacén de churn fallida: %s", error)
        raise SinPredicciones("Los artefactos de churn no se pueden leer") from error


class AlmacenLectura(Protocol):
    """Puerto: lectura de predicciones y metadata de modelos."""

    def cargar_predicciones(self) -> tuple[pl.DataFrame, dict] | None: ...

    def listar(self) -> list[dict]: ...

    def metadata_de(self, version: str) -> dict | None: ...

    def metadata_actual(self) -> dict | None: ...


class ConsultasChurn:
    """Sirve predicciones, batch e información del modelo sin entrenar ni puntuar."""

    def __init__(
        self,
        almacen: AlmacenLectura,
        contactos: Callable[[list[int]], Awaitable[pl.DataFrame]] | None = None,
    ):
        self._almacen = almacen
        self._contactos = contactos

    def _predicciones(self) -> tuple[pl.DataFrame, dict]:
        cargadas = _leer(self._almacen.cargar_predicciones)
        if cargadas is None:
            raise SinPredicciones("No hay predicciones de churn calculadas")
        return cargadas

    def _actual(self) -> dict:
        meta = _leer(self._almacen.metadata_actual)
        if meta is None:
            raise SinPredicciones("No hay un modelo de churn vigente")
        return meta

    async def _contacto_por_id(self, ids: list[int]) -> dict[int, dict]:
        if self._contactos is None:
            raise RuntimeError("ConsultasChurn sin fuente de contactos")
        df = await self._contactos(ids)
        return {
            fila["id"]: {k: fila[k] or relleno for k, relleno in CONTACTO_VACIO.items()}
            for fila in df.iter_rows(named=True)
        }

    async def usuario(self, usuario_id: int) -> dict | None:
        """Predicción detallada de un cliente, o None si no está en la población evaluada."""
        df, _ = self._predicciones()
        filas = df.filter(pl.col("usuario_id") == usuario_id).head(1).to_dicts()
        if not filas:
            return None
        fila = filas[0]
        contacto = (await self._contacto_por_id([usuario_id])).get(usuario_id, CONTACTO_VACIO)
        return {
            "usuario_id": usuario_id,
            "nombre_completo": contacto["nombre"],
            "telefono": contacto["telefono"],
            "email": contacto["correo"],
            "direccion": contacto["direccion"],
            "probabilidad_retiro": round(fila["probabilidad"] * 100, 2),
            "nivel_riesgo": fila["nivel"],
            "factores_principales": list(fila["factores"] or []),
            "explicacion_shap": json.loads(fila["shap_json"]),
            "recomendacion": RECOMENDACIONES[fila["nivel"]],
            "metricas_usuario": {
                "facturas_pendientes": int(fila["facturas_pendientes"] or 0),
                "deuda_total": float(fila["deuda_total"] or 0.0),
                "promedio_dias_pago": float(fila["promedio_dias_pago"] or 0.0),
                "pagos_puntuales": float(fila["pagos_puntuales"] or 0.0),
                "total_facturas": int(fila["total_facturas"] or 0),
            },
        }

    async def batch(self, riesgo_minimo: float | None, limit: int | None) -> dict:
        """Clientes con probabilidad >= umbral (por defecto el nivel MEDIO), de mayor a menor."""
        df, info = self._predicciones()
        meta = _leer(lambda: self._almacen.metadata_de(info["version"]))
        if meta is None:
            raise SinPredicciones(f"Sin metadata del modelo {info['version']}")
        umbral = riesgo_minimo if riesgo_minimo is not None else meta["umbrales"]["MEDIO"] * 100
        en_riesgo = df.filter(pl.col("probabilidad") * 100 >= umbral).sort(
            "probabilidad", descending=True
        )
        total = en_riesgo.height
        visibles = en_riesgo.head(limit) if limit is not None else en_riesgo
        contactos = await self._contacto_por_id(visibles["usuario_id"].to_list())
        usuarios = []
        for fila in visibles.iter_rows(named=True):
            contacto = contactos.get(fila["usuario_id"], CONTACTO_VACIO)
            usuarios.append({
                "usuario_id": fila["usuario_id"],
                "nombre_completo": contacto["nombre"],
                "telefono": contacto["telefono"],
                "email": contacto["correo"],
                "direccion": contacto["direccion"],
                "probabilidad_retiro": round(fila["probabilidad"] * 100, 2),
                "nivel_riesgo": fila["nivel"],
                "facturas_pendientes": int(fila["facturas_pendientes"] or 0),
                "deuda_total": float(fila["deuda_total"] or 0.0),
                "promedio_dias_pago": float(fila["promedio_dias_pago"] or 0.0),
                "total_facturas": int(fila["total_facturas"] or 0),
            })
        return {
            "total_en_riesgo": len(usuarios),
            "total_sin_limite": total,
            "riesgo_minimo": round(umbral, 2),
            "usuarios": usuarios,
        }

    def info(self) -> dict:
        """Información del modelo vigente: métricas, dataset, variables y versiones."""
        meta = self._actual()
        metricas = meta["metricas"]
        calidad = meta["calidad"]
        filas_tramo = meta.get("filas_por_tramo")
        if filas_tramo is None:
            logger.warning("Versión %s sin filas_por_tramo; se informa 0", meta["version"])
            filas_tramo = {}
        poblacion = poblacion_de_metadata(meta)
        return {
            "modelo_actual": {
                "fecha_entrenamiento": meta["entrenado_en"],
                "metricas": {
                    **{k: metricas.get(k) for k in _METRICAS_HEREDADAS},
                    **{k: metricas.get(k) for k in _METRICAS_NUEVAS},
                    "baseline": meta.get("baseline"),
                    "regla_vieja": meta.get("regla_vieja"),
                    "promovido": meta.get("promovido"),
                    "umbrales_nivel": meta.get("umbrales"),
                    "calidad": calidad,
                },
                "dataset": {
                    "samples_train": filas_tramo.get("entrenamiento", 0),
                    "samples_test": filas_tramo.get("prueba", 0),
                    "churn_rate": round(calidad["tasa"] * 100, 2),
                    "filas": calidad["filas"],
                    "fotos": calidad["fotos"],
                    "solo_estandar": poblacion is Poblacion.ESTANDAR,
                    "poblacion": poblacion.value,
                },
                "features_count": len(meta["variables"]),
            },
            "modelos_disponibles": self.listar()["modelos"],
            "features": list(meta["variables"]),
        }

    def listar(self) -> dict:
        """Todas las versiones guardadas, de la más reciente a la más antigua."""
        versiones = _leer(self._almacen.listar)
        if not versiones:
            raise SinPredicciones("No hay modelos de churn guardados")
        modelos = [
            {
                "model_name": m["version"],
                "saved_at": m["entrenado_en"],
                "test_accuracy": m["metricas"].get("test_accuracy"),
                "test_roc_auc": m["metricas"].get("test_roc_auc"),
            }
            for m in reversed(versiones)
        ]
        return {"total_modelos": len(modelos), "modelos": modelos}
