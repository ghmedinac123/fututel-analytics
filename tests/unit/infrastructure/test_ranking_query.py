from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.filtro_cliente_estandar import (
    filtro_poblacion_sql,
)
from futuisp_analytics.infrastructure.database.queries.ranking import (
    construir_query_ranking,
)
from futuisp_analytics.infrastructure.database.sql_periodo import (
    SQL_DIA_EMISION,
    SQL_DIAS_MES,
    SQL_DIF_VENC,
    sql_dias_mora,
    sql_dias_suspension,
    sql_periodo,
)

DIAS = "DATEDIFF(op.fecha_pago, f.emitido)"
PAGADO = "op.fecha_pago IS NOT NULL"
SUSP = sql_dias_suspension(
    SQL_DIF_VENC, "av.diapago", SQL_DIA_EMISION, SQL_DIAS_MES, "av.corteautomatico"
)


def test_query_filtra_estandar():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert filtro_poblacion_sql(Poblacion.ESTANDAR, "u", "av") in sql


def test_query_con_gracia_solo_excluye_credito():
    sql, _ = construir_query_ranking(None, Poblacion.CON_GRACIA)
    assert "NOT EXISTS (SELECT 1 FROM credito" in sql
    assert "av.diapago = 2" not in sql


def test_query_todos_sin_filtro():
    sql, _ = construir_query_ranking(None, Poblacion.TODOS)
    assert "credito" not in sql


def test_lee_columnas_de_suspension_real():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert "f.vencimiento" in sql
    assert "av.diapago" in sql
    assert "DATEDIFF(op.fecha_pago, f.emitido)" in sql


def test_excluye_en_plazo_con_suspension_real():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert (
        "NOT (op.fecha_pago IS NULL AND LOWER(TRIM(f.estado)) <> 'pagado' "
        f"AND DATEDIFF(CURDATE(), f.emitido) <= {SUSP})"
    ) in sql


def test_en_plazo_excluye_solo_si_no_pagado():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert "LOWER(TRIM(f.estado)) <> 'pagado'" in sql


def test_un_solo_case_de_periodo_con_suspension_real():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert sql.count(sql_periodo(DIAS, SUSP, PAGADO)) == 1


def test_mora_promedio_usa_sql_dias_mora():
    sql, _ = construir_query_ranking(None, Poblacion.ESTANDAR)
    assert f"AVG({sql_dias_mora('t.dias', 't.susp', 't.pagado')})" in sql
    assert f"{SUSP} AS susp" in sql
    assert "AS corte" not in sql


def test_buscar_agrega_parametro():
    sql, params = construir_query_ranking("juan", Poblacion.TODOS)
    assert params["buscar"] == "%juan%"
    assert ":umbral" in sql


def test_sin_fechas():
    sql, params = construir_query_ranking("x", Poblacion.ESTANDAR)
    assert "fecha_inicio" not in sql and "fecha_fin" not in sql
    assert "fecha_inicio" not in params and "fecha_fin" not in params


def test_buscar_escapa_comodines_like():
    _, params = construir_query_ranking(r"ju_an%x\y", Poblacion.ESTANDAR)
    assert params["buscar"] == r"%ju\_an\%x\\y%"


def test_excluye_facturas_sin_emision():
    sql, _ = construir_query_ranking(None, Poblacion.TODOS)
    assert "f.emitido > '1000-01-01'" in sql
