"""Almacén versionado en disco de modelos, datasets y predicciones de churn."""
import hashlib
import json
import logging
import os
import shutil
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import polars as pl

from futuisp_analytics.application.churn.entrenamiento import (
    ModeloChurn,
    ResultadoEntrenamientoChurn,
)
from futuisp_analytics.application.churn.variables import VARIABLES
from futuisp_analytics.domain.value_objects.poblacion import Poblacion

logger = logging.getLogger(__name__)

PREDICCIONES_RETENIDAS = 24

# Caché en proceso: ruta de ULTIMA -> (mtime_ns, (predicciones, info)).
_CACHE_PREDICCIONES: dict[str, tuple[int, tuple[pl.DataFrame, dict]]] = {}
# Caché en proceso: ruta de metadata.json -> (mtime_ns, lista de metadata).
_CACHE_METADATA: dict[str, tuple[int, list[dict]]] = {}


def _json_default(valor: Any) -> Any:
    """Serializa fechas y escalares numpy."""
    if isinstance(valor, (date, datetime)):
        return valor.isoformat()
    if hasattr(valor, "item"):
        return valor.item()
    raise TypeError(f"No serializable a JSON: {type(valor).__name__}")


def _escribir_atomico(destino: Path, escribir: Callable[[Path], None]) -> None:
    """Escribe en `<destino>.tmp` y reemplaza el destino de forma atómica."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    try:
        escribir(tmp)
        os.replace(tmp, destino)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _escribir_json(destino: Path, datos: Any) -> None:
    texto = json.dumps(datos, ensure_ascii=False, allow_nan=False, indent=2, default=_json_default)
    _escribir_atomico(destino, lambda tmp: tmp.write_text(texto, encoding="utf-8"))


def _sha256(ruta: Path) -> str:
    resumen = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            resumen.update(bloque)
    return resumen.hexdigest()


class AlmacenChurn:
    """Guarda cada versión en `<base>/churn/<version>/` y apunta la vigente con `ACTUAL`."""

    def __init__(self, base: Path = Path("models")):
        self._base = Path(base)
        self._raiz = self._base / "churn"

    def guardar_modelo(
        self,
        version: str,
        resultado: ResultadoEntrenamientoChurn,
        dataset: pl.DataFrame,
        calidad: dict,
        depuracion: dict,
        poblacion: Poblacion,
    ) -> None:
        """Persiste modelo, dataset y metadata; si fue promovido, lo marca como ACTUAL."""
        carpeta = self._raiz / version
        if carpeta.exists():
            raise ValueError(f"La versión {version} ya existe y no se sobrescribe")
        _escribir_atomico(carpeta / "modelo.joblib", lambda tmp: joblib.dump(resultado.modelo, tmp))
        ruta_dataset = carpeta / "dataset.parquet"
        _escribir_atomico(
            ruta_dataset,
            lambda tmp: dataset.sort(["T", "usuario_id"]).write_parquet(tmp),
        )
        entrada = {
            "version": version,
            "entrenado_en": datetime.now(timezone.utc).isoformat(),
            "promovido": resultado.promovido,
            "motivo": resultado.motivo,
            "metricas": resultado.metricas_modelo,
            "baseline": resultado.metricas_baseline,
            "regla_vieja": resultado.metricas_regla_vieja,
            "umbrales": resultado.umbrales,
            "particion": {k: [f.isoformat() for f in v] for k, v in resultado.particion.items()},
            "filas_por_tramo": {
                tramo: dataset.filter(pl.col("T").is_in(fotos)).height
                for tramo, fotos in resultado.particion.items()
            },
            "params": resultado.params,
            "importancias": resultado.importancias,
            "calidad": calidad,
            "depuracion": depuracion,
            "poblacion": poblacion.value,
            "solo_estandar": poblacion is Poblacion.ESTANDAR,
            "variables": list(VARIABLES),
            "dataset_sha256": _sha256(ruta_dataset),
        }
        previas = [m for m in self.listar() if m["version"] != version]
        _escribir_json(self._raiz / "metadata.json", [*previas, entrada])
        if resultado.promovido:
            _escribir_atomico(
                self._raiz / "ACTUAL", lambda tmp: tmp.write_text(version, encoding="utf-8")
            )
        logger.info("Modelo %s guardado (promovido=%s)", version, resultado.promovido)

    def cargar_actual(self) -> tuple[ModeloChurn, dict] | None:
        """Modelo vigente y su metadata, o None si aún no hay ninguno promovido."""
        ruta = self._raiz / "ACTUAL"
        if not ruta.exists():
            return None
        version = ruta.read_text(encoding="utf-8").strip()
        meta = next((m for m in self.listar() if m["version"] == version), None)
        if meta is None:
            raise RuntimeError(f"ACTUAL apunta a una versión sin metadata: {version}")
        return joblib.load(self._raiz / version / "modelo.joblib"), meta

    def listar(self) -> list[dict]:
        """Metadata de todas las versiones, de la más antigua a la más reciente.

        Se cachea en proceso por mtime de metadata.json; no modificar el resultado.
        """
        ruta = self._raiz / "metadata.json"
        if not ruta.exists():
            return []
        mtime = ruta.stat().st_mtime_ns
        clave = str(ruta.resolve())
        en_cache = _CACHE_METADATA.get(clave)
        if en_cache and en_cache[0] == mtime:
            return en_cache[1]
        lista = json.loads(ruta.read_text(encoding="utf-8"))
        _CACHE_METADATA[clave] = (mtime, lista)
        return lista

    def metadata_de(self, version: str) -> dict | None:
        """Metadata de una versión sin cargar el modelo, o None si no existe."""
        return next((m for m in self.listar() if m["version"] == version), None)

    def metadata_actual(self) -> dict | None:
        """Metadata de la versión vigente sin cargar el modelo, o None si no hay ninguna."""
        ruta = self._raiz / "ACTUAL"
        if not ruta.exists():
            return None
        return self.metadata_de(ruta.read_text(encoding="utf-8").strip())

    def guardar_predicciones(self, df: pl.DataFrame, fecha: date, version: str) -> None:
        """Guarda las predicciones del día y actualiza el puntero ULTIMA."""
        carpeta = self._raiz / "predicciones"
        _escribir_atomico(
            carpeta / f"{fecha.isoformat()}.parquet", lambda tmp: df.write_parquet(tmp)
        )
        _escribir_json(carpeta / "ULTIMA", {"fecha": fecha.isoformat(), "version": version})
        self._podar_predicciones(carpeta, conservar=fecha.isoformat() + ".parquet")

    @staticmethod
    def _podar_predicciones(carpeta: Path, conservar: str) -> None:
        """Deja solo las `PREDICCIONES_RETENIDAS` más recientes; nunca borra `conservar`."""
        archivos = sorted(carpeta.glob("*.parquet"), key=lambda p: p.name, reverse=True)
        for viejo in archivos[PREDICCIONES_RETENIDAS:]:
            if viejo.name != conservar:
                viejo.unlink()

    def cargar_predicciones(self) -> tuple[pl.DataFrame, dict] | None:
        """Últimas predicciones con su info; caché en proceso por mtime de ULTIMA."""
        ultima = self._raiz / "predicciones" / "ULTIMA"
        if not ultima.exists():
            return None
        mtime = ultima.stat().st_mtime_ns
        clave = str(ultima.resolve())
        en_cache = _CACHE_PREDICCIONES.get(clave)
        if en_cache and en_cache[0] == mtime:
            return en_cache[1]
        info = json.loads(ultima.read_text(encoding="utf-8"))
        df = pl.read_parquet(ultima.parent / f"{info['fecha']}.parquet")
        _CACHE_PREDICCIONES[clave] = (mtime, (df, info))
        return df, info

    def archivar_legado(self) -> None:
        """Mueve los modelos `.pkl` y el metadata.json antiguos a `<base>/legacy/`."""
        origenes = [*self._base.glob("churn_model_*.pkl"), self._base / "metadata.json"]
        for origen in origenes:
            if origen.is_file():
                destino = self._base / "legacy" / origen.name
                destino.parent.mkdir(exist_ok=True)
                shutil.move(origen, destino)
                logger.info("Archivado %s", origen.name)
