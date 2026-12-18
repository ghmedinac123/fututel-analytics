"""Paridad de las expresiones de suspensión del churn con el dominio."""
from datetime import date, timedelta
from itertools import product

import polars as pl

from futuisp_analytics.application.churn.suspension import (
    expr_dias_suspension,
    expr_respaldo_vencimiento,
)
from futuisp_analytics.domain.services import reglas_pago as R

EMITIDOS = [date(2026, 2, 1), date(2026, 12, 1), date(2026, 12, 15)]
OFFSETS = [None, -13, 0, 1, 2, 31, 32]
DIASPAGO = [None, 0, 2, 3, 31]
CORTES = [None, 7, 15, 23]


def _filas():
    for e, off, dp, c in product(EMITIDOS, OFFSETS, DIASPAGO, CORTES):
        venc = None if off is None else e + timedelta(days=off)
        yield e, venc, dp, c


def _df() -> pl.DataFrame:
    return pl.DataFrame(
        list(_filas()),
        schema={
            "emitido": pl.Date, "vencimiento": pl.Date,
            "diapago": pl.Int64, "corteautomatico": pl.Int64,
        },
        orient="row",
    )


def test_dias_suspension_paridad_con_dominio():
    df = _df().with_columns(expr_dias_suspension())
    assert df.schema["dias_susp"] == pl.Int64
    for e, v, dp, c, susp in df.select(
        "emitido", "vencimiento", "diapago", "corteautomatico", "dias_susp"
    ).iter_rows():
        assert susp == R.dias_suspension_de_fechas(e, v, dp, c), (e, v, dp, c)


def test_respaldo_vencimiento_es_vencimiento_invalido():
    df = _df().with_columns(expr_respaldo_vencimiento().alias("r"))
    for e, v, r in df.select("emitido", "vencimiento", "r").iter_rows():
        invalido = v is None or not 0 <= (v - e).days <= R.VENCIMIENTO_MAX_DIAS
        assert r == invalido, (e, v)
