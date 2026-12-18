"""Tests de depuración y validación de calidad del dataset de churn."""
from datetime import date

import polars as pl
import pytest

from futuisp_analytics.application.churn.calidad import (
    DatasetInvalido,
    depurar,
    validar,
)
from futuisp_analytics.application.churn.hechos import HechosChurn


def _clientes(filas: list[dict]) -> pl.DataFrame:
    esquema = {
        "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date,
        "fecha_retirado_cruda": pl.Date, "diapago": pl.Int64,
        "corteautomatico": pl.Int64, "zona": pl.Int64, "credito": pl.Int8,
    }
    base = {"fr": None, "fecha_retirado_cruda": None, "diapago": 2,
            "corteautomatico": 15, "zona": 1, "credito": 0}
    return pl.DataFrame([{**base, **f} for f in filas], schema=esquema)


def _facturas(filas: list[tuple]) -> pl.DataFrame:
    """filas: (idcliente, emitido[, vencimiento]); sin vencimiento = nulo."""
    esquema = {"idcliente": pl.Int64, "emitido": pl.Date, "total": pl.Float64,
               "fp": pl.Date, "vencimiento": pl.Date}
    return pl.DataFrame(
        [{"idcliente": f[0], "emitido": f[1], "total": 10.0, "fp": None,
          "vencimiento": f[2] if len(f) > 2 else None} for f in filas],
        schema=esquema,
    )


def _hechos(clientes: list[dict], facturas: list[tuple], soporte=()) -> HechosChurn:
    sop = pl.DataFrame(
        [{"idcliente": c, "fecha": f} for c, f in soporte],
        schema={"idcliente": pl.Int64, "fecha": pl.Date},
    )
    return HechosChurn(_facturas(facturas), _clientes(clientes), sop)


def test_facturas_sin_fecha_se_descartan():
    h = _hechos([{"id": 1, "estado": "ACTIVO"}],
                [(1, date(2024, 1, 1)), (1, None)])
    depurado, cuenta = depurar(h)
    assert cuenta["facturas_sin_fecha"] == 1
    assert depurado.facturas.height == 1


def test_retirados_sin_fecha_se_excluyen_con_sus_facturas_y_tickets():
    h = _hechos(
        [{"id": 1, "estado": "RETIRADO"}, {"id": 2, "estado": "ACTIVO"}],
        [(1, date(2024, 1, 1)), (2, date(2024, 1, 1))],
        soporte=[(1, date(2024, 2, 1)), (2, date(2024, 2, 1))],
    )
    depurado, cuenta = depurar(h)
    assert cuenta["retirados_sin_fecha"] == 1
    assert depurado.clientes["id"].to_list() == [2]
    assert depurado.facturas["idcliente"].to_list() == [2]
    assert depurado.soporte["idcliente"].to_list() == [2]


def test_reactivados_solo_se_cuentan():
    h = _hechos(
        [{"id": 1, "estado": "ACTIVO", "fecha_retirado_cruda": date(2023, 5, 1)}],
        [(1, date(2024, 1, 1))],
    )
    depurado, cuenta = depurar(h)
    assert cuenta["reactivados"] == 1
    assert depurado.clientes.height == 1
    assert depurado.clientes["fr"][0] is None


def test_facturas_post_retiro_se_descartan_y_cliente_se_queda():
    fr = date(2024, 3, 1)
    h = _hechos(
        [{"id": 1, "estado": "RETIRADO", "fr": fr}],
        [(1, date(2024, 2, 1)), (1, date(2024, 4, 15)), (1, date(2024, 4, 16))],
    )
    depurado, cuenta = depurar(h)
    assert cuenta["facturas_post_retiro"] == 1  # 16 abril > fr + 45 días
    assert depurado.facturas.height == 2
    assert depurado.clientes["id"].to_list() == [1]


def test_retirados_sin_facturas_se_excluyen():
    h = _hechos(
        [{"id": 1, "estado": "RETIRADO", "fr": date(2024, 3, 1)},
         {"id": 2, "estado": "ACTIVO"}],
        [(2, date(2024, 1, 1))],
    )
    depurado, cuenta = depurar(h)
    assert cuenta["retirados_sin_facturas"] == 1
    assert depurado.clientes["id"].to_list() == [2]


def test_claves_de_conteo_completas():
    _, cuenta = depurar(_hechos([], []))
    assert set(cuenta) == {
        "facturas_sin_fecha", "retirados_sin_fecha", "reactivados",
        "facturas_post_retiro", "retirados_sin_facturas", "vencimientos_respaldo",
    }


def test_vencimientos_respaldo_solo_cuenta_y_no_excluye():
    h = _hechos(
        [{"id": 1, "estado": "ACTIVO"}],
        [(1, date(2024, 1, 1)), (1, date(2024, 2, 1)),
         (1, date(2024, 3, 1), date(2024, 3, 2)),  # válido
         (1, date(2024, 4, 1), date(2024, 5, 3))],  # fuera de rango (32 días)
    )
    depurado, cuenta = depurar(h)
    assert cuenta["vencimientos_respaldo"] == 3
    assert depurado.facturas.height == 4


def test_vencimientos_respaldo_dos_con_vencimiento_nulo():
    h = _hechos(
        [{"id": 1, "estado": "ACTIVO"}],
        [(1, date(2024, 1, 1)), (1, date(2024, 2, 1))],
    )
    _, cuenta = depurar(h)
    assert cuenta["vencimientos_respaldo"] == 2


def _dataset(fotos: dict[date, tuple[int, int]]) -> pl.DataFrame:
    """fotos: fecha -> (n_negativos, n_positivos)."""
    filas = [(t, 0) for t, (neg, _) in fotos.items() for _ in range(neg)]
    filas += [(t, 1) for t, (_, pos) in fotos.items() for _ in range(pos)]
    return pl.DataFrame(filas, schema={"T": pl.Date, "y": pl.Int8}, orient="row")


def test_validar_caso_valido():
    ds = _dataset({date(2024, 1, 1): (49_000, 1_000), date(2024, 2, 1): (49_000, 1_000)})
    r = validar(ds)
    assert r["filas"] == 100_000
    assert r["fotos"] == 2
    assert r["positivos"] == 2_000
    assert r["tasa"] == pytest.approx(0.02)
    assert r["positivos_por_foto"] == {"2024-01-01": 1_000, "2024-02-01": 1_000}


def test_validar_pocas_filas():
    with pytest.raises(DatasetInvalido, match="filas"):
        validar(_dataset({date(2024, 1, 1): (990, 10)}))


def test_validar_tasa_alta():
    with pytest.raises(DatasetInvalido, match="tasa"):
        validar(_dataset({date(2024, 1, 1): (40_000, 20_000)}))


def test_validar_foto_sin_positivos():
    ds = _dataset({date(2024, 1, 1): (50_000, 2_000), date(2024, 2, 1): (50_000, 0)})
    with pytest.raises(DatasetInvalido, match="2024-02-01"):
        validar(ds)


def test_validar_tasa_baja():
    with pytest.raises(DatasetInvalido, match="tasa"):
        validar(_dataset({date(2024, 1, 1): (59_900, 100)}))


def test_validar_dataset_vacio_lanza_dataset_invalido():
    vacio = pl.DataFrame(schema={"T": pl.Date, "y": pl.Int8})
    with pytest.raises(DatasetInvalido):
        validar(vacio, min_filas=0)


def test_retirado_con_solo_facturas_post_retiro_queda_sin_facturas_y_excluido():
    h = _hechos(
        [{"id": 1, "estado": "RETIRADO", "fr": date(2024, 3, 1)}],
        [(1, date(2024, 6, 1))],
    )
    depurado, cuenta = depurar(h)
    assert cuenta["facturas_post_retiro"] == 1
    assert cuenta["retirados_sin_facturas"] == 1
    assert depurado.clientes.height == 0
