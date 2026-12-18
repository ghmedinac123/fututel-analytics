"""Tests de la traducción de la política estándar a SQL."""
from sqlalchemy.dialects import mysql

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.filtro_cliente_estandar import (
    condicion_estandar_orm,
    condicion_poblacion_orm,
    filtro_estandar_sql,
    filtro_poblacion_sql,
)


def test_sql_default():
    assert filtro_estandar_sql() == (
        "(a.diapago = 2 AND a.corteautomatico = 15 AND "
        "NOT EXISTS (SELECT 1 FROM credito cr WHERE cr.idcliente = u.id))"
    )


def test_sql_usa_alias():
    sql = filtro_estandar_sql("u", "av")
    assert "av.diapago = 2" in sql
    assert "av.corteautomatico = 15" in sql
    assert "cr.idcliente = u.id" in sql


def test_condicion_orm_compila():
    compilado = str(
        condicion_estandar_orm().compile(
            dialect=mysql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "diapago" in compilado
    assert "corteautomatico" in compilado
    assert "credito" in compilado


def test_filtro_poblacion_sql():
    est = filtro_poblacion_sql(Poblacion.ESTANDAR, "u", "av")
    assert "av.diapago = 2" in est and "av.corteautomatico = 15" in est and "credito" in est
    gra = filtro_poblacion_sql(Poblacion.CON_GRACIA, "u", "av")
    assert "credito" in gra and "diapago" not in gra
    assert filtro_poblacion_sql(Poblacion.TODOS) is None


def test_condicion_poblacion_orm():
    def compilar(p):
        return str(
            condicion_poblacion_orm(p).compile(
                dialect=mysql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )

    gra = compilar(Poblacion.CON_GRACIA)
    assert "credito" in gra and "diapago" not in gra
    est = compilar(Poblacion.ESTANDAR)
    assert "diapago" in est and "corteautomatico" in est and "credito" in est
    assert condicion_poblacion_orm(Poblacion.TODOS) is None
