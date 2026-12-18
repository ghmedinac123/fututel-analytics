import itertools
import sqlite3

from futuisp_analytics.domain.services import reglas_pago as R
from futuisp_analytics.infrastructure.database.sql_periodo import (
    sql_corte,
    sql_dias_mora,
    sql_dias_suspension,
    sql_periodo,
)


def test_paridad_suspension():
    con = sqlite3.connect(":memory:")
    expr = sql_dias_suspension("dv", "dp", "de", "dm", "c")
    for dv, dp, de, dm, c in itertools.product(
        [None, -13, 0, 1, 2, 31, 32], [None, 0, 2, 3, 10, 31], [1, 15], [28, 31], [None, 7, 15, 23]
    ):
        (sql,) = con.execute(
            f"SELECT {expr} FROM (SELECT ? dv, ? dp, ? de, ? dm, ? c)", (dv, dp, de, dm, c)
        ).fetchone()
        assert sql == R.dias_suspension(dv, dp, de, dm, c), (dv, dp, de, dm, c)


def test_paridad_periodo_y_mora():
    con = sqlite3.connect(":memory:")
    per, mora = sql_periodo("d", "s", "1"), sql_dias_mora("d", "s", "1")
    for d, s in itertools.product(range(-5, 45), [5, 16, 18, 25, 29]):
        p, m = con.execute(f"SELECT {per}, {mora} FROM (SELECT ? d, ? s)", (d, s)).fetchone()
        assert p == R.periodo_de_pago(d, s).value and m == R.dias_mora(d, s), (d, s)


def test_sin_pago_es_pendiente_y_sin_mora():
    con = sqlite3.connect(":memory:")
    assert con.execute(f"SELECT {sql_periodo('NULL', '16', '0')}").fetchone() == ("PENDIENTE",)
    assert con.execute(f"SELECT {sql_dias_mora('NULL', '16', '0')}").fetchone() == (0,)


def test_sql_corte():
    assert sql_corte("av.corteautomatico") == "COALESCE(av.corteautomatico, 15)"
