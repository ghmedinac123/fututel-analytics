import math
from decimal import Decimal

import polars as pl
import pytest

from futuisp_analytics.infrastructure.ml.feature_extractor import ChurnFeatureExtractor

NUMERICOS = {pl.Float64, pl.Float32, pl.Int8, pl.Int16, pl.Int32, pl.Int64,
             pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64}


class _Result:
    def __init__(self, columnas, filas):
        self._c, self._f = columnas, filas

    def keys(self):
        return self._c

    def fetchall(self):
        return self._f


class _Session:
    def __init__(self, result):
        self.result = result

    async def execute(self, *_args, **_kw):
        return self.result


def _extractor(n_filas):
    base = ChurnFeatureExtractor(session=None)
    nombres = base.get_feature_names()
    columnas = ["usuario_id", "target_churn", *nombres]
    # mezcla Decimal / int / None / float por columna
    def valor(i, fila):
        if i % 4 == 0:
            return Decimal("1.5") + fila
        if i % 4 == 1:
            return 2 + fila
        if i % 4 == 2:
            return None if fila == 0 else Decimal("3")
        return 0
    filas = [
        (fila + 1, fila % 2, *[valor(i, fila) for i in range(len(nombres))])
        for fila in range(n_filas)
    ]
    ext = ChurnFeatureExtractor(session=_Session(_Result(columnas, filas)))
    return ext, nombres


@pytest.mark.asyncio
async def test_extract_active_users_features_con_decimales():
    ext, nombres = _extractor(3)
    df = await ext.extract_active_users_features()
    assert df.height == 3
    for n in nombres:
        assert n in df.columns
        assert df.schema[n] in NUMERICOS, n
        vals = df[n].to_list()
        assert all(v is not None and math.isfinite(v) for v in vals), n


@pytest.mark.asyncio
async def test_extract_user_features_sin_filas_devuelve_none():
    ext, _ = _extractor(0)
    assert await ext.extract_user_features(1) is None


@pytest.mark.asyncio
async def test_extract_user_features_usa_solo_primera_fila():
    ext, _ = _extractor(3)
    df = await ext.extract_user_features(1)
    assert df.height == 1
    assert df["usuario_id"][0] == 1
