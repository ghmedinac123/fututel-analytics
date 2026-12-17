import itertools
import sqlite3

from futuisp_analytics.domain.services.reglas_pago import periodo_por_dias
from futuisp_analytics.infrastructure.database.sql_periodo import sql_corte, sql_periodo


def test_paridad_sql_python():
    con = sqlite3.connect(":memory:")
    casos = list(itertools.product(range(-5, 40), [None, 7, 10, 15, 23]))
    expr = sql_periodo("d", "c", "1")
    for d, c in casos:
        (sql,) = con.execute(f"SELECT {expr} FROM (SELECT ? AS d, ? AS c)", (d, c)).fetchone()
        assert sql == periodo_por_dias(d, c).value, (d, c)


def test_sin_pago_es_pendiente():
    con = sqlite3.connect(":memory:")
    (r,) = con.execute(f"SELECT {sql_periodo('NULL', '15', '0')}").fetchone()
    assert r == "PENDIENTE"


def test_sql_corte():
    assert sql_corte("av.corteautomatico") == "COALESCE(av.corteautomatico, 15)"
