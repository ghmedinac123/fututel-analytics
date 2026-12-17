import pytest

from futuisp_analytics.infrastructure.config.settings import get_settings
from futuisp_analytics.infrastructure.ml.feature_extractor import ChurnFeatureExtractor

MARCA = "a.diapago = 2"


@pytest.fixture
def extractor(monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "x")
    get_settings.cache_clear()
    yield ChurnFeatureExtractor(session=None)
    get_settings.cache_clear()


def test_training_query_con_filtro_estandar(extractor):
    assert MARCA in extractor._build_training_query(12, 3, solo_estandar=True)


def test_training_query_default_es_estandar(extractor):
    assert MARCA in extractor._build_training_query(12, 3)


def test_training_query_sin_filtro(extractor):
    assert MARCA not in extractor._build_training_query(12, 3, solo_estandar=False)


def test_user_query_no_filtra(extractor):
    assert MARCA not in extractor._build_user_query(5)


def test_active_users_query_con_filtro(extractor):
    q = extractor._build_active_users_query(solo_estandar=True)
    assert MARCA in q
    assert "u.estado = 'ACTIVO'" in q


def test_active_users_query_sin_filtro(extractor):
    assert MARCA not in extractor._build_active_users_query(solo_estandar=False)
