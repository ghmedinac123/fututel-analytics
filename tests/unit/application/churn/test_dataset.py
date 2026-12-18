"""Tests de población, etiqueta y fotos del dataset de churn."""
from datetime import date, timedelta

import polars as pl

from futuisp_analytics.application.churn.dataset import (
    construir_dataset,
    foto,
    foto_actual,
    fecha_foto_prediccion,
    fotos_entrenables,
)
from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.domain.value_objects.poblacion import Poblacion

T = date(2026, 6, 1)


def d(dias_antes: int) -> date:
    return T - timedelta(days=dias_antes)


def hechos(clientes, facturas) -> HechosChurn:
    """clientes: (id, fr, diapago, corte, credito); facturas: (id, emitido)."""
    c = pl.DataFrame(
        [(i, "ACTIVO", fr, None, dp, co, 1, cr) for i, fr, dp, co, cr in clientes],
        schema={
            "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date, "fecha_retirado_cruda": pl.Date,
            "diapago": pl.Int64, "corteautomatico": pl.Int64, "zona": pl.Int64,
            "credito": pl.Int8,
        },
        orient="row",
    )
    f = pl.DataFrame(
        [(i, e, 50.0, None, None) for i, e in facturas],
        schema={
            "idcliente": pl.Int64, "emitido": pl.Date, "total": pl.Float64,
            "fp": pl.Date, "vencimiento": pl.Date,
        },
        orient="row",
    )
    s = pl.DataFrame(schema={"idcliente": pl.Int64, "fecha": pl.Date})
    return HechosChurn(facturas=f, clientes=c, soporte=s)


def facturas_ok(i=1):
    return [(i, d(200)), (i, d(10))]


def ids(df):
    return df["usuario_id"].to_list()


def test_poblacion_basica_dentro():
    h = hechos([(1, None, 2, 15, 0)], facturas_ok())
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == [1]
    assert foto(h, T, Poblacion.ESTANDAR)["T"].to_list() == [T]


def test_sin_factura_en_45_dias_fuera():
    h = hechos([(1, None, 2, 15, 0)], [(1, d(200)), (1, d(46))])
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == []


def test_antiguedad_dos_meses_fuera():
    h = hechos([(1, None, 2, 15, 0)], [(1, d(60)), (1, d(10))])
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == []


def test_no_estandar():
    h = hechos([(1, None, 5, 15, 0)], facturas_ok())
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == []
    assert ids(foto(h, T, Poblacion.CON_GRACIA)) == [1]


def test_retirado_antes_de_t_fuera():
    h = hechos([(1, d(1), 2, 15, 0)], facturas_ok())
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == []


def test_etiqueta_limite():
    h = hechos(
        [(1, T + timedelta(days=59), 2, 15, 0), (2, T + timedelta(days=60), 2, 15, 0),
         (3, None, 2, 15, 0)],
        facturas_ok(1) + facturas_ok(2) + facturas_ok(3),
    )
    df = construir_dataset(h, [T])
    assert dict(zip(ids(df), df["y"].to_list())) == {1: 1, 2: 0, 3: 0}
    assert df.schema["y"] == pl.Int8
    assert "fr" not in df.columns


def test_credito_fuera_de_foto_actual():
    h = hechos([(1, None, 2, 15, 1)], facturas_ok())
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == [1]
    assert ids(foto_actual(h, T, Poblacion.ESTANDAR)) == []
    assert "y" not in foto_actual(hechos([(1, None, 2, 15, 0)], facturas_ok()), T).columns


def test_dataset_sin_fotos_esquema():
    h = hechos([(1, None, 2, 15, 0)], facturas_ok())
    vacio = construir_dataset(h, [])
    llena = construir_dataset(h, [T])
    assert vacio.height == 0
    assert vacio.schema == llena.schema


def test_fotos_entrenables():
    fs = fotos_entrenables(date(2026, 12, 17))
    assert fs[0] == date(2024, 7, 1)
    assert fs[-1] == date(2026, 10, 1)
    assert len(fs) == 28


def test_margen_excluye_foto_reciente():
    # 2026-10-01 + 60 = 2026-11-30; con margen 15 exige hoy >= 2026-12-15.
    assert fotos_entrenables(date(2026, 12, 14))[-1] == date(2026, 9, 1)
    assert fotos_entrenables(date(2026, 12, 15))[-1] == date(2026, 10, 1)
    assert fotos_entrenables(date(2026, 12, 14), margen_dias=0)[-1] == date(2026, 10, 1)


def test_fecha_foto_prediccion_es_dia_1():
    assert fecha_foto_prediccion(date(2026, 12, 17)) == date(2026, 12, 1)
    assert fecha_foto_prediccion(date(2026, 12, 1)) == date(2026, 12, 1)


def test_factura_exactamente_en_t_menos_45_dentro():
    h = hechos([(1, None, 2, 15, 0)], [(1, d(200)), (1, d(45))])
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == [1]


def test_antiguedad_exacta_tres_meses_dentro():
    h = hechos([(1, None, 2, 15, 0)], [(1, d(90)), (1, d(10))])
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == [1]


def test_fr_igual_a_t_dentro_y_positivo():
    h = hechos([(1, T, 2, 15, 0)], facturas_ok())
    assert ids(foto(h, T, Poblacion.ESTANDAR)) == [1]
    assert construir_dataset(h, [T])["y"].to_list() == [1]


def test_fr_no_se_expone():
    h = hechos([(1, None, 2, 15, 0)], facturas_ok())
    assert "fr" not in foto(h, T, Poblacion.ESTANDAR).columns
    assert "fr" not in foto_actual(h, T).columns


def _tres_clientes():
    return hechos(
        [(1, None, 2, 15, 0), (2, None, 3, 23, 0), (3, None, 2, 15, 1)],
        facturas_ok(1) + facturas_ok(2) + facturas_ok(3),
    )


def test_foto_actual_por_poblacion():
    h = _tres_clientes()
    assert sorted(ids(foto_actual(h, T, Poblacion.CON_GRACIA))) == [1, 2]
    assert ids(foto_actual(h, T, Poblacion.ESTANDAR)) == [1]
    assert sorted(ids(foto_actual(h, T, Poblacion.TODOS))) == [1, 2, 3]
    assert sorted(ids(foto_actual(h, T))) == [1, 2]  # defecto CON_GRACIA


def test_construir_dataset_no_filtra_credito():
    h = _tres_clientes()
    assert sorted(ids(construir_dataset(h, [T], Poblacion.CON_GRACIA))) == [1, 2, 3]
    assert ids(construir_dataset(h, [T], Poblacion.ESTANDAR)) == [1, 3]
    assert sorted(ids(construir_dataset(h, [T]))) == [1, 2, 3]
