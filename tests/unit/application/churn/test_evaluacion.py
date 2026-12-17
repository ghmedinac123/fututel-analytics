from datetime import date

import json

import numpy as np
import polars as pl
import pytest

from futuisp_analytics.application.churn.evaluacion import (
    RECOMENDACIONES,
    TOLERANCIA_P100,
    decidir_promocion,
    lift_decil,
    metricas,
    nivel,
    precision_at_k,
    puntaje_baseline,
    puntaje_regla_vieja,
    umbrales_nivel,
)

T1, T2 = date(2026, 1, 1), date(2026, 2, 1)


def _df():
    return pl.DataFrame(
        {
            "T": [T1] * 4 + [T2] * 4,
            "y": [1, 0, 1, 0, 0, 1, 0, 0],
            "facturas_vencidas": [3.0, 0.0, 1.0, None, 0.0, 4.0, 1.0, 0.0],
            "dias_sin_pago": [90.0, 5.0, 10.0, None, 1.0, 70.0, 2.0, 3.0],
        }
    ).with_columns(pl.col("y").cast(pl.Int8))


def test_baseline_y_regla_vieja_con_nulos():
    df = _df()
    assert puntaje_baseline(df).tolist() == [3090, 5, 1010, 0, 1, 4070, 1002, 3]
    regla = puntaje_regla_vieja(df)
    assert regla[0] == 1_000_000 + 3090
    assert regla[2] == 1010 and regla[3] == 0
    assert regla[5] == 1_000_000 + 4070


def test_precision_at_k_media_por_foto():
    df = _df()
    p = np.array([0.9, 0.1, 0.8, 0.2, 0.1, 0.9, 0.2, 0.3])
    assert precision_at_k(df, p, 2) == pytest.approx((1.0 + 0.5) / 2)
    # k mayor que la foto: se usan todas las filas (2/4 y 1/4)
    assert precision_at_k(df, p, 100) == pytest.approx((0.5 + 0.25) / 2)


def test_lift_decil():
    df = pl.DataFrame(
        {"T": [T1] * 10, "y": [1, 0, 0, 0, 0, 0, 0, 0, 0, 0]}
    ).with_columns(pl.col("y").cast(pl.Int8))
    p = np.arange(10, 0, -1, dtype=float)
    assert lift_decil(df, p) == pytest.approx(1.0 / 0.1)


def test_niveles_fronteras_exactas():
    u = umbrales_nivel(0.125)  # potencia de 2: las fronteras son exactas en binario
    assert u == {"CRÍTICO": 0.625, "ALTO": 0.375, "MEDIO": 0.1875}
    assert nivel(0.625, u) == "CRÍTICO"
    assert nivel(0.624, u) == "ALTO"
    assert nivel(0.375, u) == "ALTO"
    assert nivel(0.374, u) == "MEDIO"
    assert nivel(0.1875, u) == "MEDIO"
    assert nivel(0.187, u) == "BAJO"
    assert set(RECOMENDACIONES) == {"CRÍTICO", "ALTO", "MEDIO", "BAJO"}


def _m(pos, pr, p100, lift=3.0):
    return {"positivos": pos, "pr_auc": pr, "lift_decil": lift,
            "precision_at_k": {"100": p100}}


def test_puerta_tres_casos():
    base = _m(100, 0.2, 0.3)
    ok, motivo = decidir_promocion(_m(100, 0.3, 0.4), base)
    assert ok and motivo
    ok, motivo = decidir_promocion(_m(100, 0.1, 0.4), base)
    assert not ok and "PR-AUC" in motivo
    ok, motivo = decidir_promocion(_m(59, 0.3, 0.4), base)
    assert not ok and "positivos" in motivo
    ok, _ = decidir_promocion(_m(100, 0.3, 0.2), base)
    assert not ok


def test_puerta_lift_peor_no_promueve():
    ok, motivo = decidir_promocion(_m(100, 0.3, 0.4, lift=2.0), _m(100, 0.2, 0.3))
    assert not ok and "lift" in motivo.lower()


def test_puerta_frontera_tolerancia_p100():
    assert TOLERANCIA_P100 == 0.01
    base = _m(100, 0.2, 0.13)
    ok, _ = decidir_promocion(_m(100, 0.3, 0.12), base)
    assert ok
    ok, motivo = decidir_promocion(_m(100, 0.3, 0.1199), base)
    assert not ok and "@100" in motivo


def test_metricas_heredadas_y_tipos():
    df = _df()
    p = np.array([0.9, 0.1, 0.8, 0.2, 0.1, 0.9, 0.2, 0.3])
    m = metricas(df, p, 0.5)
    for k in ("pr_auc", "roc_auc", "brier", "lift_decil", "test_accuracy",
              "test_precision", "test_recall", "test_f1", "test_roc_auc", "cv_roc_auc"):
        assert type(m[k]) is float
    assert m["positivos"] == 3 and type(m["positivos"]) is int
    assert set(m["precision_at_k"]) == {"50", "100", "200"}
    assert m["test_roc_auc"] == m["roc_auc"]
    assert m["test_accuracy"] == pytest.approx(1.0)
    assert m["cv_roc_auc"] == pytest.approx(1.0)


def test_metricas_sin_positivos_devuelve_none_y_es_json():
    df = _df().with_columns(y=pl.lit(0).cast(pl.Int8))
    m = metricas(df, np.linspace(0, 1, 8), 0.5)
    assert m["roc_auc"] is None and m["test_roc_auc"] is None and m["cv_roc_auc"] is None
    assert m["test_precision"] == 0.0
    json.dumps(m, allow_nan=False)


def test_metricas_tramo_vacio():
    with pytest.raises(ValueError, match="tramo vacío"):
        metricas(_df().clear(), np.array([]), 0.5)


def test_lift_decil_dos_fotos():
    df = pl.DataFrame(
        {"T": [T1] * 10 + [T2] * 10, "y": [1] + [0] * 9 + [0] * 5 + [1] * 2 + [0] * 3}
    ).with_columns(pl.col("y").cast(pl.Int8))
    p = np.concatenate([np.arange(10, 0, -1.0), np.arange(10, 0, -1.0)])
    # foto 1: top 1 fila acierta (1.0/0.1=10); foto 2: top 1 fila no acierta (0)
    assert lift_decil(df, p) == pytest.approx(5.0)


def test_regla_vieja_no_activa_con_pocos_dias():
    df = pl.DataFrame(
        {"T": [T1, T1], "y": [0, 0], "facturas_vencidas": [3.0, 2.0],
         "dias_sin_pago": [60.0, 90.0]}
    )
    assert puntaje_regla_vieja(df).tolist() == [3060, 2090]


def test_puerta_igualdad_exacta_promueve():
    base = _m(60, 0.2, 0.3)
    ok, _ = decidir_promocion(_m(60, 0.2, 0.3), base)
    assert ok


def test_puerta_motivo_precision_at_100():
    ok, motivo = decidir_promocion(_m(100, 0.3, 0.2), _m(100, 0.2, 0.3))
    assert not ok and "@100" in motivo


def test_puerta_robusta_a_flotantes():
    media = 0.11499999999999999  # 46/400 por aritmética flotante; mínimo 0.125 - 0.01
    base = _m(100, 0.2, 0.125)
    ok, _ = decidir_promocion(_m(100, 0.3, media), base)
    assert ok
    ok, _ = decidir_promocion(_m(100, 0.3, 0.1149), base)
    assert not ok


def test_puerta_barrido_un_cliente_menos_siempre_promueve():
    for j in range(1, 101):
        ok, motivo = decidir_promocion(_m(100, 0.3, (j - 1) / 100), _m(100, 0.2, j / 100))
        assert ok, (j, motivo)
