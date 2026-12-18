"""Tests de los endpoints de ranking con un caso de uso falso (sin BD ni Redis)."""
import pytest
from fastapi.testclient import TestClient

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.interfaces.api.main import app
from futuisp_analytics.interfaces.api.v1.endpoints.analytics import get_ranking_use_case


class CasoUsoFalso:
    def __init__(self):
        self.args = None

    async def execute(self, **kwargs):
        self.args = kwargs
        return {"filtros": {"orden": kwargs["orden"]}, "datos": []}

    async def estadisticas(self, poblacion):
        return {"total_usuarios": 0, "poblacion": poblacion.value}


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
    assert r.json() == {"total_usuarios": 0, "poblacion": "todos"}


def _pob(falso):
    return falso.args["poblacion"]


def test_ranking_poblacion_por_defecto_con_gracia(client, falso):
    assert client.get("/api/v1/analytics/global-ranking").status_code == 200
    assert _pob(falso) is Poblacion.CON_GRACIA


def test_ranking_alias_solo_estandar_true(client, falso):
    client.get("/api/v1/analytics/global-ranking?solo_estandar=true")
    assert _pob(falso) is Poblacion.ESTANDAR


def test_ranking_alias_solo_estandar_false(client, falso):
    client.get("/api/v1/analytics/global-ranking?solo_estandar=false")
    assert _pob(falso) is Poblacion.TODOS


def test_ranking_poblacion_gana_sobre_alias(client, falso):
    client.get("/api/v1/analytics/global-ranking?poblacion=todos&solo_estandar=true")
    assert _pob(falso) is Poblacion.TODOS


def test_ranking_poblacion_invalida_422(client):
    assert client.get("/api/v1/analytics/global-ranking?poblacion=xx").status_code == 422


def test_stats_poblacion_por_defecto(client):
    assert client.get("/api/v1/analytics/global-stats").json()["poblacion"] == "con_gracia"


def test_top_users_responde_poblacion_y_solo_estandar(monkeypatch):
    from futuisp_analytics.interfaces.api.v1.endpoints import analytics
    from futuisp_analytics.infrastructure.database.connection import get_db_session

    llamadas = []

    class RepoFalso:
        def __init__(self, session):
            pass

        async def obtener_top_usuarios(self, **kwargs):
            llamadas.append(kwargs)
            return []

    async def sin_cache(redis, key, ttl, calcular):
        return await calcular()

    monkeypatch.setattr(analytics, "FacturaRepositoryImpl", RepoFalso)
    monkeypatch.setattr(analytics, "cacheado", sin_cache)
    app.dependency_overrides[get_db_session] = lambda: None
    try:
        c = TestClient(app)
        url = "/api/v1/analytics/top-users?fecha_inicio=2026-01-01&fecha_fin=2026-02-01"
        r = c.get(url)
        assert r.status_code == 200
        assert r.json()["poblacion"] == "con_gracia"
        assert r.json()["solo_estandar"] is False
        assert llamadas[-1]["poblacion"] is Poblacion.CON_GRACIA
        r = c.get(url + "&poblacion=estandar")
        assert r.json()["poblacion"] == "estandar"
        assert r.json()["solo_estandar"] is True
    finally:
        app.dependency_overrides.clear()


def test_cache_clear_invalida_tambien_el_memo(monkeypatch):
    from futuisp_analytics.interfaces.api.v1.endpoints import analytics

    patrones = []

    class Memo:
        async def clear_pattern(self, pattern):
            patrones.append(pattern)
            return 3

    monkeypatch.setattr(analytics, "_cache_ranking", Memo())
    r = TestClient(app).delete("/api/v1/analytics/cache/clear", params={"pattern": "ranking:*"})
    assert r.status_code == 200 and r.json()["keys_deleted"] == 3
    assert patrones == ["ranking:*"]


def test_annual_analysis_resuelve_el_anio_de_la_ruta(monkeypatch):
    """Regresión: `{año}` (no ASCII) no era parámetro para Starlette y la ruta daba 404."""
    from futuisp_analytics.interfaces.api.v1.endpoints import analytics
    from futuisp_analytics.infrastructure.database.connection import get_db_session

    llamadas = []

    class CasoAnualFalso:
        def __init__(self, repo):
            pass

        async def execute(self, **kwargs):
            llamadas.append(kwargs)
            return {"año": kwargs["año"]}

    async def sin_cache(redis, key, ttl, calcular):
        return await calcular()

    monkeypatch.setattr(analytics, "FacturaRepositoryImpl", lambda session: None)
    monkeypatch.setattr(analytics, "ObtenerAnalisisAnual", CasoAnualFalso)
    monkeypatch.setattr(analytics, "cacheado", sin_cache)
    app.dependency_overrides[get_db_session] = lambda: None
    try:
        c = TestClient(app)
        r = c.get("/api/v1/analytics/annual-analysis/2026?poblacion=todos")
        assert r.status_code == 200
        assert r.json() == {"año": 2026}
        assert llamadas[-1]["año"] == 2026
        assert llamadas[-1]["poblacion"] is Poblacion.TODOS
        assert c.get("/api/v1/analytics/annual-analysis/2019").status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_rutas_sin_parametros_no_ascii():
    """Starlette solo reconoce `{nombre}` ASCII; cualquier otro queda como texto literal."""
    import re

    for ruta in app.routes:
        for nombre in re.findall(r"\{([^}:]+)", getattr(ruta, "path", "")):
            assert nombre.isascii(), f"{ruta.path}: parámetro no ASCII '{nombre}'"
