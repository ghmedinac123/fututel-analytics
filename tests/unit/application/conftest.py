import pytest

from futuisp_analytics.application.use_cases import obtener_ranking_global


@pytest.fixture(autouse=True)
def _limpiar_locks():
    obtener_ranking_global._locks.clear()
    yield
    obtener_ranking_global._locks.clear()
