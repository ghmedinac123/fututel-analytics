import polars as pl
import pytest

from futuisp_analytics.application.use_cases.obtener_ranking_global import (
    ObtenerRankingGlobal,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("solo_estandar", [True, False])
async def test_resultado_vacio_incluye_filtros(monkeypatch, solo_estandar):
    class RepoFalso:
        async def obtener_contadores(self, buscar, solo_estandar, umbral):
            return pl.DataFrame()

    caso = ObtenerRankingGlobal(session=None, repo=RepoFalso())
    res = await caso.execute(buscar="x", solo_estandar=solo_estandar)
    assert res["total_usuarios"] == 0
    assert res["filtros"]["solo_estandar"] is solo_estandar
    assert res["filtros"]["buscar"] == "x"
