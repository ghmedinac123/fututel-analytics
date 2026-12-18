"""Tests del almacén versionado de modelos y predicciones de churn."""
import json
import os
from datetime import date

import polars as pl
import pytest

from futuisp_analytics.application.churn.entrenamiento import ResultadoEntrenamientoChurn
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.ml.almacen_churn import AlmacenChurn


def _resultado(modelo, promovido: bool) -> ResultadoEntrenamientoChurn:
    return ResultadoEntrenamientoChurn(
        modelo=modelo,
        particion={"prueba": [date(2026, 1, 1)]},
        metricas_modelo={"pr_auc": 0.5, "lift": None},
        metricas_baseline={"pr_auc": 0.3},
        metricas_regla_vieja={"pr_auc": 0.2},
        umbrales={"ALTO": 0.1},
        promovido=promovido,
        motivo="ok" if promovido else "no supera",
        params={"max_depth": 4},
        importancias=[{"variable": "dias_sin_pago", "importance": 1.0}],
    )


def _guardar(almacen, resultado, dataset, version, poblacion=Poblacion.ESTANDAR):
    almacen.guardar_modelo(version, resultado, dataset, {"filas": 1}, {"reactivados": 0}, poblacion)


def test_ida_y_vuelta_modelo_y_metadata(tmp_path, modelo_entrenado, dataset_sintetico):
    almacen = AlmacenChurn(tmp_path)
    _guardar(almacen, _resultado(modelo_entrenado.modelo, True), dataset_sintetico, "churn_a")
    modelo, meta = almacen.cargar_actual()
    assert meta["version"] == "churn_a" and meta["promovido"] is True
    assert meta["particion"] == {"prueba": ["2026-01-01"]}
    assert meta["regla_vieja"] == {"pr_auc": 0.2} and meta["solo_estandar"] is True
    assert meta["poblacion"] == "estandar"
    assert meta["filas_por_tramo"]["prueba"] == dataset_sintetico.filter(
        pl.col("T") == date(2026, 1, 1)
    ).height
    assert len(meta["dataset_sha256"]) == 64 and meta["importancias"][0]["importance"] == 1.0
    assert almacen.listar()[0]["version"] == "churn_a"
    assert (tmp_path / "churn" / "churn_a" / "dataset.parquet").exists()
    fotos = dataset_sintetico.sort(["T", "usuario_id"])
    assert modelo.predecir(fotos).tolist() == modelo_entrenado.modelo.predecir(fotos).tolist()
    json.loads((tmp_path / "churn" / "metadata.json").read_text())
    assert not list(tmp_path.rglob("*.tmp"))


def test_no_promovido_no_cambia_actual(tmp_path, modelo_entrenado, dataset_sintetico):
    almacen = AlmacenChurn(tmp_path)
    _guardar(almacen, _resultado(modelo_entrenado.modelo, True), dataset_sintetico, "churn_a")
    _guardar(almacen, _resultado(modelo_entrenado.modelo, False), dataset_sintetico, "churn_b")
    assert almacen.cargar_actual()[1]["version"] == "churn_a"
    assert [m["version"] for m in almacen.listar()] == ["churn_a", "churn_b"]


def test_sin_modelo_actual(tmp_path):
    assert AlmacenChurn(tmp_path).cargar_actual() is None
    assert AlmacenChurn(tmp_path).listar() == []


def test_cache_de_predicciones_por_mtime(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    assert almacen.cargar_predicciones() is None
    almacen.guardar_predicciones(pl.DataFrame({"a": [1]}), date(2026, 3, 1), "v1")
    df1, info = almacen.cargar_predicciones()
    assert info == {"fecha": "2026-03-01", "version": "v1"}
    assert almacen.cargar_predicciones()[0] is df1
    almacen.guardar_predicciones(pl.DataFrame({"a": [2]}), date(2026, 3, 2), "v2")
    ultima = tmp_path / "churn" / "predicciones" / "ULTIMA"
    os.utime(ultima, ns=(1, ultima.stat().st_mtime_ns + 10**9))
    df2, info2 = almacen.cargar_predicciones()
    assert df2["a"].to_list() == [2] and info2["version"] == "v2"


def test_archivar_legado_idempotente(tmp_path):
    (tmp_path / "churn_model_2025-11.pkl").write_bytes(b"x")
    (tmp_path / "metadata.json").write_text("{}")
    (tmp_path / "churn").mkdir()
    (tmp_path / "churn" / "metadata.json").write_text("[]")
    almacen = AlmacenChurn(tmp_path)
    almacen.archivar_legado()
    almacen.archivar_legado()
    assert (tmp_path / "legacy" / "churn_model_2025-11.pkl").exists()
    assert (tmp_path / "legacy" / "metadata.json").exists()
    assert not (tmp_path / "metadata.json").exists()
    assert (tmp_path / "churn" / "metadata.json").read_text() == "[]"


def test_archivar_legado_sin_archivos(tmp_path):
    AlmacenChurn(tmp_path / "no_existe").archivar_legado()


def test_version_existente_no_se_sobrescribe(tmp_path, modelo_entrenado, dataset_sintetico):
    almacen = AlmacenChurn(tmp_path)
    resultado = _resultado(modelo_entrenado.modelo, True)
    _guardar(almacen, resultado, dataset_sintetico, "churn_a")
    with pytest.raises(ValueError, match="churn_a"):
        _guardar(almacen, resultado, dataset_sintetico, "churn_a")
    assert len(almacen.listar()) == 1


def test_fallo_de_escritura_limpia_tmp(tmp_path):
    from futuisp_analytics.infrastructure.ml.almacen_churn import _escribir_atomico

    def falla(tmp):
        tmp.write_text("parcial")
        raise OSError("disco lleno")

    with pytest.raises(OSError):
        _escribir_atomico(tmp_path / "x.json", falla)
    assert list(tmp_path.iterdir()) == []


def test_metadata_sin_cargar_modelo(tmp_path, modelo_entrenado, dataset_sintetico):
    almacen = AlmacenChurn(tmp_path)
    assert almacen.metadata_actual() is None and almacen.metadata_de("churn_a") is None
    _guardar(almacen, _resultado(modelo_entrenado.modelo, True), dataset_sintetico, "churn_a")
    _guardar(almacen, _resultado(modelo_entrenado.modelo, False), dataset_sintetico, "churn_b")
    assert almacen.metadata_actual()["version"] == "churn_a"
    assert almacen.metadata_de("churn_b")["promovido"] is False
    assert almacen.metadata_de("otra") is None


def test_retencion_de_24_predicciones(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    for i in range(30):
        almacen.guardar_predicciones(
            pl.DataFrame({"a": [i]}), date(2024 + i // 12, i % 12 + 1, 1), "v1"
        )
    carpeta = tmp_path / "churn" / "predicciones"
    nombres = sorted(p.name for p in carpeta.glob("*.parquet"))
    assert len(nombres) == 24
    assert nombres[0] == "2024-07-01.parquet" and nombres[-1] == "2026-06-01.parquet"
    assert almacen.cargar_predicciones()[1]["fecha"] == "2026-06-01"


def test_retencion_no_borra_la_recien_escrita_aunque_sea_antigua(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    for i in range(24):
        almacen.guardar_predicciones(pl.DataFrame({"a": [i]}), date(2026, 1, 1 + i), "v1")
    almacen.guardar_predicciones(pl.DataFrame({"a": [0]}), date(2020, 1, 1), "v1")
    assert (tmp_path / "churn" / "predicciones" / "2020-01-01.parquet").exists()


def test_metadata_poblacion_y_solo_estandar_coherentes(tmp_path, modelo_entrenado, dataset_sintetico):
    almacen = AlmacenChurn(tmp_path)
    _guardar(
        almacen, _resultado(modelo_entrenado.modelo, True), dataset_sintetico, "churn_g",
        Poblacion.CON_GRACIA,
    )
    meta = almacen.cargar_actual()[1]
    assert meta["poblacion"] == "con_gracia" and meta["solo_estandar"] is False
