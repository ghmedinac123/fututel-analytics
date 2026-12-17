"""Tests de claves de caché de los endpoints analytics."""
from futuisp_analytics.interfaces.api.v1.endpoints.analytics import cache_key


def test_cache_key_distingue_flag():
    a = cache_key("metricas", "2026-12-01", "all", solo_estandar=True)
    b = cache_key("metricas", "2026-12-01", "all", solo_estandar=False)
    assert a != b
    assert a.endswith(":std1")
    assert b.endswith(":std0")


def test_cache_key_formato():
    assert (
        cache_key("metricas", "2026-12-01", "2027-01-01", "all", solo_estandar=True)
        == "metricas:2026-12-01:2027-01-01:all:std1"
    )
