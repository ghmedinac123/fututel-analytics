"""Tests de los jobs de entrenamiento y puntuación con una fuente falsa."""
import dataclasses
import json
from datetime import date, timedelta

import polars as pl
import pytest

from futuisp_analytics.application.churn import jobs
from futuisp_analytics.application.churn.calidad import DatasetInvalido
from futuisp_analytics.application.churn.dataset import foto_actual
from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.ml.almacen_churn import AlmacenChurn

HOY = date(2026, 3, 15)
N_CLIENTES = 600
CADA_N_RIESGO = 3


def _mes(i: int) -> date:
    return date(2024 + i // 12, i % 12 + 1, 1)


def _hechos_sinteticos() -> HechosChurn:
    """600 clientes con factura mensual desde 2024-01; 1 de cada 3 paga tarde y se retira."""
    clientes, facturas = [], []
    riesgo = list(range(CADA_N_RIESGO, N_CLIENTES + 1, CADA_N_RIESGO))
    for i in range(1, N_CLIENTES + 1):
        fr = None
        if i % CADA_N_RIESGO == 0:
            fr = date(2024, 7, 5) + timedelta(days=riesgo.index(i) * 3)
        clientes.append(
            (i, "RETIRADO" if fr else "ACTIVO", fr, fr, 2, 15, 1 + i % 3, 0)
        )
        for m in range(27):
            emitido = _mes(m)
            if emitido > HOY or (fr and emitido > fr):
                break
            pendientes = fr is not None and (fr - emitido).days < 75
            if fr is None:
                fp = emitido + timedelta(days=3)
            elif pendientes:
                fp = None if (fr - emitido).days < 40 else emitido + timedelta(days=28)
            else:
                fp = emitido + timedelta(days=3)
            facturas.append((i, emitido, 50.0, fp, emitido + timedelta(days=1)))
    return HechosChurn(
        facturas=pl.DataFrame(
            facturas,
            schema={
                "idcliente": pl.Int64, "emitido": pl.Date, "total": pl.Float64,
                "fp": pl.Date, "vencimiento": pl.Date,
            },
            orient="row",
        ),
        clientes=pl.DataFrame(
            clientes,
            schema={
                "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date,
                "fecha_retirado_cruda": pl.Date, "diapago": pl.Int64,
                "corteautomatico": pl.Int64, "zona": pl.Int64, "credito": pl.Int8,
            },
            orient="row",
        ),
        soporte=pl.DataFrame(schema={"idcliente": pl.Int64, "fecha": pl.Date}),
    )


class FuenteFalsa:
    def __init__(self):
        self.hechos = _hechos_sinteticos()

    async def extraer(self) -> HechosChurn:
        return self.hechos

    async def contactos(self, ids):
        raise AssertionError("los jobs no piden contactos")


@pytest.mark.asyncio
async def test_entrenar_genera_metadata_y_predicciones(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    resumen = await jobs.entrenar(
        FuenteFalsa(), almacen, HOY, min_filas=1000, version="churn_test"
    )
    assert resumen["version"] == "churn_test" and resumen["promovido"] is True
    modelo, meta = almacen.cargar_actual()
    assert meta["version"] == "churn_test" and meta["calidad"]["filas"] >= 1000
    preds, info = almacen.cargar_predicciones()
    assert info == {"fecha": "2026-03-01", "version": "churn_test"}
    assert preds.height > 0 and preds["probabilidad"].is_between(0, 1).all()
    assert resumen["predicciones"]["filas"] == preds.height
    json.dumps(resumen, allow_nan=False)


@pytest.mark.asyncio
async def test_dataset_invalido_no_guarda_nada(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    with pytest.raises(DatasetInvalido):
        await jobs.entrenar(FuenteFalsa(), almacen, HOY, min_filas=10**9)
    assert not list(tmp_path.rglob("*"))


@pytest.mark.asyncio
async def test_puntuar_sin_modelo_actual(tmp_path):
    with pytest.raises(jobs.SinModeloActual):
        await jobs.puntuar(FuenteFalsa(), AlmacenChurn(tmp_path), HOY)


@pytest.mark.asyncio
async def test_puntuar_con_modelo_actual(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    fuente = FuenteFalsa()
    await jobs.entrenar(fuente, almacen, HOY, min_filas=1000, version="v1")
    resumen = await jobs.puntuar(fuente, almacen, HOY + timedelta(days=1))
    assert resumen["version"] == "v1" and resumen["filas"] > 0
    assert almacen.cargar_predicciones()[1]["fecha"] == "2026-03-01"


@pytest.mark.asyncio
async def test_puntuar_usa_foto_del_dia_1(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    fuente = FuenteFalsa()
    await jobs.entrenar(fuente, almacen, HOY, min_filas=1000, version="v1")
    resumen = await jobs.puntuar(fuente, almacen, date(2026, 3, 20))
    preds, info = almacen.cargar_predicciones()
    esperado = foto_actual(jobs.depurar(fuente.hechos)[0], date(2026, 3, 1))
    assert resumen["fecha"] == info["fecha"] == "2026-03-01"
    assert sorted(preds["usuario_id"].to_list()) == sorted(esperado["usuario_id"].to_list())


@pytest.mark.asyncio
async def test_puntuar_usa_poblacion_del_modelo(tmp_path, caplog):
    almacen = AlmacenChurn(tmp_path)
    fuente = FuenteFalsa()
    await jobs.entrenar(fuente, almacen, HOY, min_filas=1000, version="v1")
    base = (await jobs.puntuar(fuente, almacen, HOY))["filas"]
    with caplog.at_level("WARNING"):
        resumen = await jobs.puntuar(fuente, almacen, HOY, Poblacion.TODOS)
    assert resumen["filas"] == base
    assert "poblacion" in caplog.text
    assert "todos" in caplog.text


def test_poblacion_de_metadata():
    assert jobs.poblacion_de_metadata({"solo_estandar": True}) is Poblacion.ESTANDAR
    assert jobs.poblacion_de_metadata({"solo_estandar": False}) is Poblacion.TODOS
    assert jobs.poblacion_de_metadata(
        {"poblacion": "con_gracia", "solo_estandar": False}
    ) is Poblacion.CON_GRACIA
    assert jobs.poblacion_de_metadata({}) is Poblacion.ESTANDAR


@pytest.mark.asyncio
async def test_entrenar_guarda_poblacion_en_metadata(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    await jobs.entrenar(FuenteFalsa(), almacen, HOY, min_filas=1000, version="v1")
    _, meta = almacen.cargar_actual()
    assert meta["poblacion"] == "con_gracia" and meta["solo_estandar"] is False
    await jobs.entrenar(
        FuenteFalsa(), almacen, HOY, Poblacion.ESTANDAR, min_filas=1000, version="v2"
    )
    metas = {m["version"]: m for m in almacen.listar()}
    assert metas["v2"]["poblacion"] == "estandar" and metas["v2"]["solo_estandar"] is True


@pytest.mark.asyncio
async def test_puntuar_sin_poblacion_no_avisa(tmp_path, caplog):
    almacen = AlmacenChurn(tmp_path)
    fuente = FuenteFalsa()
    await jobs.entrenar(
        fuente, almacen, HOY, Poblacion.ESTANDAR, min_filas=1000, version="v1"
    )
    with caplog.at_level("WARNING"):
        await jobs.puntuar(fuente, almacen, HOY)
    assert "ignorada" not in caplog.text and not caplog.records


@pytest.mark.asyncio
async def test_puntuar_con_modelo_legado_usa_estandar(tmp_path):
    almacen = AlmacenChurn(tmp_path)
    fuente = FuenteFalsa()
    await jobs.entrenar(fuente, almacen, HOY, min_filas=1000, version="v1")
    modelo, meta = almacen.cargar_actual()
    legado = {k: v for k, v in meta.items() if k != "poblacion"}
    legado["solo_estandar"] = True
    almacen.cargar_actual = lambda: (modelo, legado)
    # Activos 1 y 2: el primero con crédito, el segundo con plantilla distinta.
    clientes = fuente.hechos.clientes.with_columns(
        credito=pl.when(pl.col("id") == 1).then(1).otherwise(pl.col("credito")).cast(pl.Int8),
        diapago=pl.when(pl.col("id") == 2).then(5).otherwise(pl.col("diapago")),
    )
    fuente.hechos = dataclasses.replace(fuente.hechos, clientes=clientes)
    resumen = await jobs.puntuar(fuente, almacen, HOY)
    hechos = jobs.depurar(fuente.hechos)[0]
    estandar = foto_actual(hechos, date(2026, 3, 1), Poblacion.ESTANDAR)
    con_gracia = foto_actual(hechos, date(2026, 3, 1), Poblacion.CON_GRACIA)
    assert resumen["filas"] == estandar.height < con_gracia.height
    ids = set(almacen.cargar_predicciones()[0]["usuario_id"].to_list())
    assert 1 not in ids and 2 not in ids
