from futuisp_analytics.infrastructure.database.queries.ranking import (
    construir_query_ranking,
)
from futuisp_analytics.infrastructure.database.sql_periodo import sql_periodo
from futuisp_analytics.infrastructure.database.filtro_cliente_estandar import (
    filtro_estandar_sql,
)


def test_query_incluye_filtro_estandar():
    sql, _ = construir_query_ranking(None, True)
    assert filtro_estandar_sql("u", "av") in sql


def test_query_sin_filtro_si_false():
    sql, _ = construir_query_ranking(None, False)
    assert filtro_estandar_sql("u", "av") not in sql
    assert "NOT EXISTS" not in sql


def test_optimo_incluye_adelantados():
    sql, _ = construir_query_ranking(None, True)
    assert "BETWEEN 0 AND 10" not in sql
    assert "< 10" in sql


def test_excluye_en_plazo():
    sql, _ = construir_query_ranking(None, True)
    assert "op.fecha_pago IS NULL AND LOWER(TRIM(f.estado)) <> 'pagado' AND DATEDIFF(CURDATE(), f.emitido)" in sql
    assert "COALESCE(av.corteautomatico, 15)" in sql


def test_buscar_agrega_parametro():
    sql, params = construir_query_ranking("juan", False)
    assert params["buscar"] == "%juan%"
    assert ":umbral" in sql


def test_en_plazo_excluye_solo_si_no_pagado():
    sql, _ = construir_query_ranking(None, True)
    assert "LOWER(TRIM(f.estado)) <> 'pagado'" in sql


def test_un_solo_case_de_periodo():
    sql, _ = construir_query_ranking(None, True)
    esperado = sql_periodo(
        "DATEDIFF(op.fecha_pago, f.emitido)",
        "(COALESCE(av.corteautomatico, 15) + 1)",
        "op.fecha_pago IS NOT NULL",
    )
    assert sql.count(esperado) == 1


def test_sin_fechas():
    sql, params = construir_query_ranking("x", True)
    assert "fecha_inicio" not in sql and "fecha_fin" not in sql
    assert "fecha_inicio" not in params and "fecha_fin" not in params


def test_buscar_escapa_comodines_like():
    _, params = construir_query_ranking(r"ju_an%x\y", True)
    assert params["buscar"] == r"%ju\_an\%x\\y%"
