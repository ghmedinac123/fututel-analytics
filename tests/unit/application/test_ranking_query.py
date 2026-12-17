from futuisp_analytics.application.use_cases.obtener_ranking_global import (
    construir_query_ranking,
)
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
    assert "<= 10" in sql


def test_excluye_en_plazo():
    sql, _ = construir_query_ranking(None, True)
    assert "op.fecha_pago IS NULL AND LOWER(TRIM(f.estado)) <> 'pagado' AND DATEDIFF(CURDATE(), f.emitido)" in sql
    assert "COALESCE(av.corteautomatico, 0)" in sql


def test_buscar_agrega_parametro():
    sql, params = construir_query_ranking("juan", False)
    assert params["buscar"] == "%juan%"
    assert ":umbral" in sql


def test_en_plazo_excluye_solo_si_no_pagado():
    sql, _ = construir_query_ranking(None, True)
    assert "LOWER(TRIM(f.estado)) <> 'pagado'" in sql
