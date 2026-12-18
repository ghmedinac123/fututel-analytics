import asyncio

import pytest

from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.application.services.cache_en_memoria import CacheConMemo
from futuisp_analytics.application.use_cases.obtener_ranking_global import (
    ObtenerRankingGlobal,
)
from tests.unit.application.test_ranking_snapshot import FILAS, RepoFalso, _df


class CacheCaida:
    """Redis caído: get -> None, set -> False."""

    def __init__(self):
        self.gets = 0
        self.sets = 0

    async def get(self, key):
        self.gets += 1
        return None

    async def set(self, key, value, ttl=None):
        self.sets += 1
        return False


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


K = "ranking:snapshot:all:pob:estandar"


@pytest.mark.asyncio
async def test_peticiones_frias_concurrentes_con_redis_caido_calculan_una_vez():
    repo = RepoFalso(_df(FILAS))
    caso = ObtenerRankingGlobal(repo, CacheConMemo(CacheCaida()), 3)
    res = await asyncio.gather(*[caso.snapshot(None, Poblacion.ESTANDAR) for _ in range(5)])
    assert repo.llamadas == 1
    assert all(r == res[0] for r in res)


@pytest.mark.asyncio
async def test_memo_vigente_evita_llamar_al_interno():
    interno = CacheCaida()
    cache = CacheConMemo(interno, reloj=Reloj())
    assert await cache.set(K, [1], ttl=300) is False
    gets = interno.gets
    assert await cache.get(K) == [1]
    assert interno.gets == gets


@pytest.mark.asyncio
async def test_memo_expira_con_reloj_falso():
    reloj = Reloj()
    interno = CacheCaida()
    cache = CacheConMemo(interno, ttl_memo=300, reloj=reloj)
    await cache.set(K, [1], ttl=10)
    reloj.t = 9
    assert await cache.get(K) == [1]
    reloj.t = 11
    assert await cache.get(K) is None
    assert interno.gets == 1


@pytest.mark.asyncio
async def test_usa_ttl_memo_si_no_hay_ttl():
    reloj = Reloj()
    cache = CacheConMemo(CacheCaida(), ttl_memo=50, reloj=reloj)
    await cache.set(K, [1])
    reloj.t = 49
    assert await cache.get(K) == [1]
    reloj.t = 51
    assert await cache.get(K) is None


@pytest.mark.asyncio
async def test_solo_memoriza_claves_de_snapshot():
    cache = CacheConMemo(CacheCaida())
    await cache.set("otra:clave", [1], ttl=300)
    assert await cache.get("otra:clave") is None


@pytest.mark.asyncio
async def test_maximo_64_entradas_descarta_la_mas_antigua():
    cache = CacheConMemo(CacheCaida())
    for i in range(65):
        await cache.set(f"ranking:snapshot:{i}:std1", [i], ttl=300)
    assert await cache.get("ranking:snapshot:0:std1") is None
    assert await cache.get("ranking:snapshot:1:std1") == [1]
    assert await cache.get("ranking:snapshot:64:std1") == [64]


@pytest.mark.asyncio
async def test_delegacion_al_interno_cuando_no_hay_memo():
    class Interno(CacheCaida):
        async def get(self, key):
            return {"x": 1}

        async def set(self, key, value, ttl=None):
            return True

    cache = CacheConMemo(Interno())
    assert await cache.get(K) == {"x": 1}
    assert await cache.set(K, [1], ttl=5) is True


@pytest.mark.asyncio
async def test_memo_nunca_dura_mas_que_ttl_memo_por_defecto_30():
    reloj = Reloj()
    cache = CacheConMemo(CacheCaida(), reloj=reloj)
    await cache.set(K, [1], ttl=300)
    reloj.t = 29
    assert await cache.get(K) == [1]
    reloj.t = 31
    assert await cache.get(K) is None


class CacheConPatron(CacheCaida):
    def __init__(self):
        super().__init__()
        self.patrones = []

    async def clear_pattern(self, pattern):
        self.patrones.append(pattern)
        return 7


@pytest.mark.asyncio
async def test_clear_pattern_limpia_memo_y_delega():
    interno = CacheConPatron()
    cache = CacheConMemo(interno)
    await cache.set(K, [1], ttl=300)
    await cache.set("ranking:snapshot:juan:std0", [2], ttl=300)
    borradas = await cache.clear_pattern("ranking:snapshot:all:*")
    assert borradas == 7 and interno.patrones == ["ranking:snapshot:all:*"]
    assert await cache.get(K) is None
    assert await cache.get("ranking:snapshot:juan:std0") == [2]
    await cache.clear_pattern("ranking:*")
    assert await cache.get("ranking:snapshot:juan:std0") is None
