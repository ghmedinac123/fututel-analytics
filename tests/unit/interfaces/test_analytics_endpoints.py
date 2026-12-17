"""Tests de los endpoints de ranking con un caso de uso falso (sin BD ni Redis)."""
import pytest
from fastapi.testclient import TestClient

from futuisp_analytics.interfaces.api.main import app
from futuisp_analytics.interfaces.api.v1.endpoints.analytics import get_ranking_use_case


class CasoUsoFalso:
    def __init__(self):
        self.args = None

    async def execute(self, **kwargs):
        self.args = kwargs
        return {"filtros": {"orden": kwargs["orden"]}, "datos": []}

    async def estadisticas(self, solo_estandar):
        return {"total_usuarios": 0, "solo_estandar": solo_estandar}


@pytest.fixture
def falso():
    falso = CasoUsoFalso()
    app.dependency_overrides[get_ranking_use_case] = lambda: falso
    yield falso
    app.dependency_overrides.clear()


@pytest.fixture
def client(falso):
    # Sin `with`: no ejecuta el lifespan (no conecta a BD ni Redis).
    return TestClient(app)


def test_ranking_ignora_fechas_y_no_las_devuelve(client, falso):
    r = client.get("/api/v1/analytics/global-ranking?fecha_inicio=2026-01-01")
    assert r.status_code == 200
    assert "fecha_inicio" not in r.json()["filtros"]
    assert "fecha_inicio" not in falso.args


def test_ranking_orden_invalido_422(client):
    assert client.get("/api/v1/analytics/global-ranking?orden=otro").status_code == 422


def test_ranking_buscar_demasiado_largo_422(client):
    r = client.get("/api/v1/analytics/global-ranking", params={"buscar": "x" * 101})
    assert r.status_code == 422


def test_stats_delega_en_caso_de_uso(client):
    r = client.get("/api/v1/analytics/global-stats?solo_estandar=false")
    assert r.status_code == 200
    assert r.json() == {"total_usuarios": 0, "solo_estandar": False}
