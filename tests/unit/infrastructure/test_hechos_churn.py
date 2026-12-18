from datetime import date

import polars as pl
import pytest

from futuisp_analytics.infrastructure.ml.hechos_churn import (
    _SQL_FACTURAS,
    ExtractorHechosChurn,
    fecha_segura,
)


class _Result:
    def __init__(self, columnas, filas):
        self._columnas, self._filas = columnas, filas

    def keys(self):
        return self._columnas

    def fetchall(self):
        return self._filas


class _Session:
    """Sesión falsa: responde según la tabla consultada."""

    def __init__(self, facturas=(), clientes=(), soporte=(), contactos=()):
        self.respuestas = {
            "FROM facturas": (["idcliente", "emitido", "total", "fp", "vencimiento"], list(facturas)),
            "FROM usuarios u": (
                ["id", "estado", "fecha_retirado", "diapago", "corteautomatico", "zona", "credito"],
                list(clientes)),
            "FROM soporte": (["idcliente", "fecha"], list(soporte)),
            "WHERE id IN": (
                ["id", "nombre", "telefono", "movil", "correo", "direccion"], list(contactos)),
        }
        self.params = None

    async def execute(self, query, params=None):
        self.params = params
        sql = str(query)
        for clave, (columnas, filas) in self.respuestas.items():
            if clave in sql:
                return _Result(columnas, filas)
        raise AssertionError(sql)


def test_sql_facturas_extrae_vencimiento():
    assert "CAST(f.vencimiento AS CHAR) AS vencimiento" in str(_SQL_FACTURAS)


@pytest.mark.asyncio
async def test_vencimiento_valido_se_convierte_a_fecha():
    s = _Session(facturas=[(1, "2026-01-01", 10.0, None, "2026-01-02")])
    h = await ExtractorHechosChurn(s).extraer()
    assert h.facturas["vencimiento"][0] == date(2026, 1, 2)


def test_fechas_basura_a_null():
    df = pl.DataFrame({"x": ["0000-00-00", None, "2026-01-05 10:00:00", "basura"]})
    out = df.select(fecha_segura("x"))["x"].to_list()
    assert out == [None, None, date(2026, 1, 5), None]


@pytest.mark.asyncio
async def test_reactivado_sin_fr():
    s = _Session(clientes=[(1, "ACTIVO", "2025-03-01", 2, 15, 3, 0)])
    c = (await ExtractorHechosChurn(s).extraer()).clientes
    assert c["fr"][0] is None
    assert c["fecha_retirado_cruda"][0] == date(2025, 3, 1)


@pytest.mark.asyncio
async def test_retirado_con_fecha():
    s = _Session(clientes=[(1, "RETIRADO", "2026-02-10", 2, 15, 3, 1)])
    c = (await ExtractorHechosChurn(s).extraer()).clientes
    assert c["fr"][0] == date(2026, 2, 10)


@pytest.mark.asyncio
async def test_esquemas():
    s = _Session(
        facturas=[(1, "2026-01-01", 50000.0, "0000-00-00", "0000-00-00")],
        clientes=[(1, "ACTIVO", "0000-00-00", 2, 15, 3, 0)],
        soporte=[(1, "2026-01-03")],
    )
    h = await ExtractorHechosChurn(s).extraer()
    assert dict(h.facturas.schema) == {
        "idcliente": pl.Int64, "emitido": pl.Date, "total": pl.Float64, "fp": pl.Date,
        "vencimiento": pl.Date}
    assert h.facturas["vencimiento"][0] is None
    assert dict(h.clientes.schema) == {
        "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date, "fecha_retirado_cruda": pl.Date,
        "diapago": pl.Int64, "corteautomatico": pl.Int64, "zona": pl.Int64, "credito": pl.Int8}
    assert dict(h.soporte.schema) == {"idcliente": pl.Int64, "fecha": pl.Date}


@pytest.mark.asyncio
async def test_esquemas_con_tablas_vacias():
    h = await ExtractorHechosChurn(_Session()).extraer()
    assert h.facturas.height == 0 and h.facturas.schema["fp"] == pl.Date
    assert h.clientes.schema["credito"] == pl.Int8


@pytest.mark.asyncio
async def test_contactos_movil_preferente():
    s = _Session(contactos=[
        (1, "Ana", "111", "300", None, None),
        (2, "Beto", "222", "", "b@x.com", "Calle 1"),
        (3, "Cami", None, None, "", "  "),
        (4, None, None, None, None, None),
    ])
    df = await ExtractorHechosChurn(s).contactos([1, 2, 3, 4])
    assert s.params == {"ids": [1, 2, 3, 4]}
    assert df.columns == ["id", "nombre", "telefono", "correo", "direccion"]
    assert df["telefono"].to_list() == ["300", "222", "Sin teléfono", "Sin teléfono"]
    assert df["correo"].to_list() == ["Sin correo", "b@x.com", "Sin correo", "Sin correo"]
    assert df["direccion"].to_list() == ["Sin dirección", "Calle 1", "Sin dirección", "Sin dirección"]
    assert df["nombre"].to_list() == ["Ana", "Beto", "Cami", "Sin nombre"]


@pytest.mark.asyncio
async def test_zona_no_numerica_a_null():
    s = _Session(clientes=[(1, "ACTIVO", None, 2, 15, "x", 0), (2, "ACTIVO", None, 2, 15, "7", 0)])
    c = (await ExtractorHechosChurn(s).extraer()).clientes
    assert c["zona"].to_list() == [None, 7]


@pytest.mark.asyncio
async def test_contactos_vacio_sin_consultar():
    class _Nada:
        async def execute(self, *a, **k):
            raise AssertionError("no debe consultar")

    df = await ExtractorHechosChurn(_Nada()).contactos([])
    assert df.height == 0
    assert df.columns == ["id", "nombre", "telefono", "correo", "direccion"]
