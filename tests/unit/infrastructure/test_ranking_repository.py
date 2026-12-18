import json
from decimal import Decimal

import polars as pl
import pytest

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.repositories.ranking_repository_impl import (
    RankingRepositoryImpl,
)

COLUMNAS = [
    "usuario_id", "nombre", "cedula", "telefono", "movil", "correo", "direccion",
    "estado", "total_facturas", "facturas_optimas", "facturas_aceptables",
    "facturas_criticas", "facturas_pendientes", "dias_mora_promedio",
]


class _Result:
    def __init__(self, filas):
        self._filas = filas

    def fetchall(self):
        return self._filas

    def keys(self):
        return COLUMNAS


class _Session:
    def __init__(self, filas):
        self.filas = filas
        self.params = None

    async def execute(self, query, params):
        self.params = params
        return _Result(self.filas)


FILAS = [
    (1, "Ana", None, "111", "300", None, None, "ACTIVO",
     Decimal("10"), Decimal("6"), Decimal("2"), Decimal("1"), Decimal("1"), Decimal("2.345")),
    (2, "Beto", "99", "222", "", "b@x.com", "Calle 1", "ACTIVO",
     Decimal("8"), Decimal("8"), Decimal("0"), Decimal("0"), Decimal("0"), None),
    (3, "Cami", "98", None, None, "c@x.com", "Calle 2", "ACTIVO",
     Decimal("7"), Decimal("7"), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")),
]


@pytest.mark.asyncio
async def test_rellenos_y_telefono():
    sesion = _Session(FILAS)
    df = await RankingRepositoryImpl(sesion).obtener_contadores("x", Poblacion.ESTANDAR, 6)
    assert sesion.params["umbral"] == 6
    assert df["cedula"].to_list() == ["Sin cédula", "99", "98"]
    assert df["telefono"].to_list() == ["300", "222", "Sin teléfono"]
    assert df["correo"][0] == "Sin correo"
    assert df["direccion"][0] == "Sin dirección"
    assert df["dias_mora_promedio"].to_list() == [2.3, 0.0, 0.0]


@pytest.mark.asyncio
async def test_json_con_tipos_nativos():
    df = await RankingRepositoryImpl(_Session(FILAS)).obtener_contadores(None, Poblacion.TODOS, 6)
    datos = json.loads(json.dumps(df.to_dicts(), default=str))
    assert isinstance(datos[0]["dias_mora_promedio"], float)
    for col in ("total_facturas", "facturas_optimas", "facturas_aceptables",
                "facturas_criticas", "facturas_pendientes"):
        assert isinstance(datos[0][col], int)
        assert df.schema[col] == pl.Int64


@pytest.mark.asyncio
async def test_sin_filas_devuelve_dataframe_vacio():
    df = await RankingRepositoryImpl(_Session([])).obtener_contadores(None, Poblacion.CON_GRACIA, 6)
    assert df.height == 0
