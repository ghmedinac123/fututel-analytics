"""Tests del helper `cacheado`."""
import pytest

from futuisp_analytics.interfaces.api.v1.cache_helper import cacheado


class CacheFalsa:
    def __init__(self, datos=None):
        self.datos = dict(datos or {})
        self.sets = []

    async def get(self, key):
        return self.datos.get(key)

    async def set(self, key, value, ttl=None):
        self.sets.append((key, value, ttl))
        self.datos[key] = value
        return True


@pytest.mark.asyncio
async def test_acierto_no_calcula():
    cache = CacheFalsa({"k": {"a": 1}})
    llamadas = []

    async def calcular():
        llamadas.append(1)
        return {"a": 2}

    assert await cacheado(cache, "k", 60, calcular) == {"a": 1}
    assert llamadas == []
    assert cache.sets == []


@pytest.mark.asyncio
async def test_fallo_calcula_una_vez_y_guarda():
    cache = CacheFalsa()
    llamadas = []

    async def calcular():
        llamadas.append(1)
        return {"a": 2}

    assert await cacheado(cache, "k", 60, calcular) == {"a": 2}
    assert llamadas == [1]
    assert cache.sets == [("k", {"a": 2}, 60)]


@pytest.mark.asyncio
async def test_valor_falsy_no_none_es_acierto():
    cache = CacheFalsa({"k": {}})

    async def calcular():
        raise AssertionError("no debe calcular")

    assert await cacheado(cache, "k", 60, calcular) == {}
