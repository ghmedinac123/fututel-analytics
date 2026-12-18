"""Tests de claves de caché de los endpoints analytics."""
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.interfaces.api.v1.endpoints.analytics import cache_key


def test_cache_key_distingue_poblacion():
    claves = {
        p: cache_key("metricas", "2026-12-01", "all", poblacion=p) for p in Poblacion
    }
    assert len(set(claves.values())) == len(Poblacion)
    for p, k in claves.items():
        assert k.endswith(f":pob:{p.value}")


def test_cache_key_formato():
    assert cache_key("metricas", "a", poblacion=Poblacion.TODOS) == "metricas:a:pob:todos"
    assert (
        cache_key("metricas", "2026-12-01", "2027-01-01", "all", poblacion=Poblacion.CON_GRACIA)
        == "metricas:2026-12-01:2027-01-01:all:pob:con_gracia"
    )
