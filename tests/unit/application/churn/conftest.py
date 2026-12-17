from datetime import date

import numpy as np
import polars as pl
import pytest

from futuisp_analytics.application.churn.variables import VARIABLES

N_FOTOS = 16
FILAS_POR_FOTO = 400


def _fotos_mensuales(n: int) -> list[date]:
    return [date(2025 + (m // 12), m % 12 + 1, 1) for m in range(n)]


def _generar(extra: float) -> pl.DataFrame:
    """16 fotos x 400 filas; `extra` es el peso de pagos_tardios_6m en la señal."""
    rng = np.random.default_rng(7)
    partes = []
    for i, foto in enumerate(_fotos_mensuales(N_FOTOS)):
        n = FILAS_POR_FOTO
        venc = rng.poisson(0.8, n).astype(float)
        dias = np.clip(rng.gamma(2.0, 15.0, n) + venc * 20, 0, None)
        columnas = {nombre: rng.normal(size=n) for nombre in VARIABLES}
        logit = (
            -4.2 + 0.5 * venc + 0.03 * dias + extra * columnas["pagos_tardios_6m"]
            + rng.normal(0, 0.5, n)
        )
        y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(np.int8)
        columnas["facturas_vencidas"] = venc
        columnas["dias_sin_pago"] = dias
        columnas["pagos_puntuales_3m"][::17] = np.nan
        partes.append(
            pl.DataFrame(
                {
                    "usuario_id": np.arange(n) + i * n,
                    **columnas,
                    "ultima_emision": [foto] * n,
                    "deuda_vencida": rng.random(n) * 100,
                    "total_facturas": rng.integers(1, 20, n),
                    "pct_puntual_6m": rng.random(n),
                    "T": [foto] * n,
                    "y": y,
                }
            )
        )
    return pl.concat(partes).with_columns(pl.col("y").cast(pl.Int8))


@pytest.fixture
def dataset_sintetico() -> pl.DataFrame:
    """16 fotos mensuales x 400 filas.

    y depende de facturas_vencidas, dias_sin_pago y pagos_tardios_6m (esta última no la ve
    la línea base, así que el modelo puede superarla y la puerta promover).
    """
    return _generar(0.9)


@pytest.fixture
def dataset_sintetico_2vars() -> pl.DataFrame:
    """Igual, pero y depende solo de facturas_vencidas y dias_sin_pago (la línea base basta)."""
    return _generar(0.0)


@pytest.fixture(scope="module")
def modelo_entrenado():
    """ResultadoEntrenamientoChurn entrenado una vez por módulo con el dataset sintético."""
    from futuisp_analytics.application.churn.entrenamiento import entrenar

    return entrenar(_generar(0.9))
