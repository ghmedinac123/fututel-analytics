import asyncio
import json

import polars as pl
import pytest

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.application.use_cases.obtener_ranking_global import (
    ObtenerRankingGlobal,
    clave_snapshot,
)


class CacheFalsa:
    def __init__(self):
        self.datos: dict[str, str] = {}

    async def get(self, key):
        raw = self.datos.get(key)
        return None if raw is None else json.loads(raw)

    async def set(self, key, value, ttl=None):
        self.datos[key] = json.dumps(value, default=str)
        return True


class RepoFalso:
    def __init__(self, df):
        self.df = df
        self.llamadas = 0

    async def obtener_contadores(self, buscar, poblacion, umbral):
        self.llamadas += 1
        await asyncio.sleep(0.01)
        return self.df


def _df(filas):
    """filas: (id, optimas, aceptables, criticas, pendientes)."""
    return pl.DataFrame(
        {
            "usuario_id": [f[0] for f in filas],
            "nombre": [f"n{f[0]}" for f in filas],
            "cedula": ["c"] * len(filas),
            "telefono": ["t"] * len(filas),
            "correo": ["e"] * len(filas),
            "direccion": ["d"] * len(filas),
            "estado": ["activo"] * len(filas),
            "facturas_optimas": [f[1] for f in filas],
            "facturas_aceptables": [f[2] for f in filas],
            "facturas_criticas": [f[3] for f in filas],
            "facturas_pendientes": [f[4] for f in filas],
            "total_facturas": [sum(f[1:]) for f in filas],
            "facturas_puntuales": [f[1] + f[2] for f in filas],
            "facturas_morosas": [f[3] + f[4] for f in filas],
            "dias_mora_promedio": [1.5] * len(filas),
        },
        schema_overrides={
            "usuario_id": pl.Int64,
            "facturas_optimas": pl.Int64,
            "facturas_aceptables": pl.Int64,
            "facturas_criticas": pl.Int64,
            "facturas_pendientes": pl.Int64,
            "total_facturas": pl.Int64,
            "facturas_puntuales": pl.Int64,
            "facturas_morosas": pl.Int64,
            "dias_mora_promedio": pl.Float64,
        },
    )


def _caso(filas):
    repo = RepoFalso(_df(filas))
    return ObtenerRankingGlobal(repo, CacheFalsa(), 3), repo


FILAS = [(1, 6, 0, 0, 0), (2, 3, 0, 3, 0), (3, 0, 0, 0, 6), (4, 6, 0, 0, 0), (5, 3, 0, 3, 0)]


def test_buscar_all_no_pisa_el_snapshot_completo():
    """Regresión: buscar "all" reutilizaba la clave del ranking completo."""
    assert clave_snapshot("all", Poblacion.CON_GRACIA) != clave_snapshot(None, Poblacion.CON_GRACIA)


def test_clave_snapshot():
    assert clave_snapshot(None, Poblacion.CON_GRACIA) == "ranking:snapshot:all:pob:con_gracia"
    assert clave_snapshot("ab", Poblacion.TODOS) == "ranking:snapshot:q:ab:pob:todos"
    assert clave_snapshot(None, Poblacion.ESTANDAR) != clave_snapshot(None, Poblacion.TODOS)


@pytest.mark.asyncio
async def test_segunda_llamada_no_consulta_bd():
    caso, repo = _caso(FILAS)
    await caso.execute(pagina=1, por_pagina=2)
    await caso.execute(pagina=2, por_pagina=2)
    await caso.estadisticas(Poblacion.CON_GRACIA)
    assert repo.llamadas == 1


@pytest.mark.asyncio
async def test_buscar_distinto_no_comparte_snapshot():
    caso, repo = _caso(FILAS)
    assert clave_snapshot("a", Poblacion.ESTANDAR) != clave_snapshot("b", Poblacion.ESTANDAR)
    await caso.execute(buscar="a")
    await caso.execute(buscar="b")
    assert repo.llamadas == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("orden", ["peor", "mejor"])
async def test_paginacion_completa_sin_duplicados(orden):
    caso, _ = _caso([(i, 3, 0, 3, 0) for i in range(1, 8)])
    ids = []
    for pagina in (1, 2, 3):
        res = await caso.execute(pagina=pagina, por_pagina=3, orden=orden)
        ids += [u["usuario_id"] for u in res["usuarios"]]
    assert sorted(ids) == list(range(1, 8))
    assert len(ids) == len(set(ids))


@pytest.mark.asyncio
async def test_orden_mejor_desempata_por_id():
    caso, _ = _caso(FILAS)
    mejor = await caso.execute(orden="mejor")
    assert [u["usuario_id"] for u in mejor["usuarios"]] == [1, 4, 2, 5, 3]
    peor = await caso.execute(orden="peor")
    assert [u["usuario_id"] for u in peor["usuarios"]] == [3, 2, 5, 1, 4]


@pytest.mark.asyncio
async def test_tipos_nativos_desde_cache():
    caso, _ = _caso(FILAS)
    await caso.execute()
    res = await caso.execute()
    u = res["usuarios"][0]
    assert isinstance(u["score"], float)
    assert isinstance(u["dias_mora_promedio"], float)
    assert isinstance(u["facturas_morosas"], int)


@pytest.mark.asyncio
@pytest.mark.parametrize("poblacion", list(Poblacion))
async def test_vacio(poblacion):
    caso, _ = _caso([])
    caso.repo.df = pl.DataFrame()
    res = await caso.execute(buscar="x", poblacion=poblacion)
    assert res["total_usuarios"] == 0
    assert res["usuarios"] == []
    assert res["filtros"] == {
        "buscar": "x", "nivel_riesgo": None, "poblacion": poblacion.value,
        "solo_estandar": poblacion is Poblacion.ESTANDAR,
    }
    stats = await caso.estadisticas(poblacion)
    assert stats["total_usuarios"] == 0
    assert stats["score_promedio_general"] == 0


@pytest.mark.asyncio
async def test_concurrencia_una_consulta():
    caso, repo = _caso(FILAS)
    await asyncio.gather(*(caso.snapshot(None, Poblacion.ESTANDAR) for _ in range(5)))
    assert repo.llamadas == 1


@pytest.mark.asyncio
async def test_filtra_nivel_riesgo():
    caso, _ = _caso(FILAS)
    res = await caso.execute(nivel_riesgo="bajo")
    assert res["total_usuarios"] == 2
    assert {u["usuario_id"] for u in res["usuarios"]} == {1, 4}
    assert all(u["nivel_riesgo"] == "BAJO" for u in res["usuarios"])


@pytest.mark.asyncio
async def test_estadisticas_claves():
    caso, _ = _caso(FILAS)
    s = await caso.estadisticas(Poblacion.ESTANDAR)
    assert set(s) == {
        "poblacion", "solo_estandar", "total_usuarios", "por_nivel_riesgo", "score_promedio_general",
        "facturas_totales", "facturas_puntuales", "facturas_morosas",
    }
    assert s["total_usuarios"] == 5
    assert s["facturas_totales"] == 30


@pytest.mark.asyncio
async def test_buscar_normalizado():
    assert clave_snapshot("  juan ", Poblacion.ESTANDAR) == clave_snapshot("JUAN", Poblacion.ESTANDAR) == clave_snapshot("juan", Poblacion.ESTANDAR)
    assert clave_snapshot("   ", Poblacion.ESTANDAR) == "ranking:snapshot:all:pob:estandar"
    caso, repo = _caso(FILAS)
    res = await caso.execute(buscar="   ")
    assert res["filtros"]["buscar"] is None
    await caso.execute(buscar="  Juan ")
    await caso.execute(buscar="JUAN")
    assert repo.llamadas == 2  # all + juan
    res = await caso.execute(buscar="  Juan ")
    assert res["filtros"]["buscar"] == "Juan"


@pytest.mark.asyncio
async def test_locks_acotados():
    from futuisp_analytics.application.use_cases import obtener_ranking_global as m

    caso, _ = _caso(FILAS)
    for q in ("a", "b", "c", "d"):
        await caso.snapshot(q, Poblacion.ESTANDAR)
    assert not [k for k in m._locks if ":a:" in k or ":b:" in k or ":c:" in k or ":d:" in k]
    await caso.snapshot(None, Poblacion.ESTANDAR)
    assert set(m._locks) <= {f"ranking:snapshot:all:pob:{p.value}" for p in Poblacion}


@pytest.mark.asyncio
async def test_contrato_usuarios_tiene_las_13_claves():
    caso, _ = _caso(FILAS)
    res = await caso.execute()
    esperado = [
        "usuario_id", "nombre", "cedula", "telefono", "correo", "direccion", "estado",
        "score", "nivel_riesgo", "total_facturas", "facturas_puntuales",
        "facturas_morosas", "dias_mora_promedio",
    ]
    for u in res["usuarios"]:
        assert sorted(u) == sorted(esperado)
