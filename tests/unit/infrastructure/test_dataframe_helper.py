from decimal import Decimal

import polars as pl

from futuisp_analytics.infrastructure.database.dataframe import resultado_a_dataframe


class _FakeResult:
    def __init__(self, columnas, filas):
        self._columnas = columnas
        self._filas = filas

    def fetchall(self):
        return self._filas

    def keys(self):
        return self._columnas


def test_decimal_se_convierte_a_float64():
    res = _FakeResult(["id", "x"], [(1, Decimal("3.25")), (2, Decimal("1.5"))])
    df = resultado_a_dataframe(res)
    assert df.schema["x"] == pl.Float64
    assert isinstance(df["x"][0], float)
    assert df["x"][0] == 3.25


def test_vacio_conserva_columnas():
    df = resultado_a_dataframe(_FakeResult(["a", "b"], []))
    assert df.height == 0
    assert df.columns == ["a", "b"]


def test_columna_con_nulos_iniciales_infiere_tipo():
    filas = [(None,)] * 150 + [("hola",)]
    df = resultado_a_dataframe(_FakeResult(["t"], filas))
    assert df["t"][-1] == "hola"
