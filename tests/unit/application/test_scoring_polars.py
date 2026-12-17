"""Paridad entre el scoring vectorizado en Polars y ScoreCalculator."""
import random

import polars as pl

from futuisp_analytics.application.services.scoring_polars import agregar_score
from futuisp_analytics.domain.services.score_calculator import ScoreCalculator

UMBRAL = 3


def _filas_aleatorias(n: int, semilla: int = 42) -> list[dict]:
    rng = random.Random(semilla)
    filas = []
    for _ in range(n):
        total = rng.randint(0, 60)
        restante = total
        contadores = []
        for _ in range(4):
            c = rng.randint(0, restante)
            contadores.append(c)
            restante -= c
        optimas, aceptables, criticas, pendientes = contadores
        filas.append(
            {
                "total_facturas": total,
                "facturas_optimas": optimas,
                "facturas_aceptables": aceptables,
                "facturas_criticas": criticas,
                "facturas_pendientes": pendientes,
            }
        )
    return filas


def test_paridad_con_score_calculator_en_2000_combinaciones():
    filas = _filas_aleatorias(2000)
    df = agregar_score(pl.DataFrame(filas), UMBRAL)

    assert df["score"].dtype == pl.Float64
    assert df["nivel_riesgo"].dtype == pl.Utf8
    for fila, res in zip(filas, df.iter_rows(named=True)):
        esperado = ScoreCalculator.calcular_score(
            fila["total_facturas"],
            fila["facturas_optimas"],
            fila["facturas_aceptables"],
            fila["facturas_criticas"],
            fila["facturas_pendientes"],
        )
        assert res["score"] == esperado, fila
        assert res["nivel_riesgo"] == ScoreCalculator.calcular_nivel_riesgo(
            esperado, fila["total_facturas"], UMBRAL
        ), fila
        assert res["facturas_puntuales"] == fila["facturas_optimas"]
        assert res["facturas_morosas"] == (
            fila["facturas_aceptables"]
            + fila["facturas_criticas"]
            + fila["facturas_pendientes"]
        )


def test_total_cero_da_score_cero_y_sin_evaluar():
    df = pl.DataFrame(
        {
            "total_facturas": [0],
            "facturas_optimas": [0],
            "facturas_aceptables": [0],
            "facturas_criticas": [0],
            "facturas_pendientes": [0],
        }
    )
    res = agregar_score(df, UMBRAL).row(0, named=True)
    assert res["score"] == 0.0
    assert res["nivel_riesgo"] == "SIN_EVALUAR"


def test_paridad_exhaustiva_incluye_empates_de_redondeo():
    """agregar_score (Polars) coincide con ScoreCalculator en todas las combinaciones,
    incluidos los empates de redondeo (p. ej. 75/8 = 9.375)."""
    filas = [
        {
            "total_facturas": t,
            "facturas_optimas": o,
            "facturas_aceptables": a,
            "facturas_criticas": c,
            "facturas_pendientes": t - o - a - c,
        }
        for t in range(1, 25)
        for o in range(t + 1)
        for a in range(t - o + 1)
        for c in range(t - o - a + 1)
    ]
    df = agregar_score(pl.DataFrame(filas), UMBRAL)
    for fila, score in zip(filas, df["score"]):
        esperado = ScoreCalculator.calcular_score(
            fila["total_facturas"],
            fila["facturas_optimas"],
            fila["facturas_aceptables"],
            fila["facturas_criticas"],
            fila["facturas_pendientes"],
        )
        assert score == esperado, fila
