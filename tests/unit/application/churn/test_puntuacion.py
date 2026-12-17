import json

import polars as pl
import pytest

from futuisp_analytics.application.churn.evaluacion import nivel
from futuisp_analytics.application.churn.explicacion import TEXTOS, explicar
from futuisp_analytics.application.churn.puntuacion import puntuar
from futuisp_analytics.application.churn.variables import VARIABLES


@pytest.fixture
def foto(dataset_sintetico):
    return dataset_sintetico.filter(pl.col("T") == pl.col("T").max()).head(60)


def test_cada_variable_tiene_texto():
    assert set(VARIABLES) <= set(TEXTOS)
    for nombre in VARIABLES:
        assert "{v" in TEXTOS[nombre]


def test_explicar_devuelve_top_3_sin_plantillas(modelo_entrenado, foto):
    res = explicar(modelo_entrenado.modelo, foto)
    assert len(res) == foto.height
    for fila in res:
        assert len(fila) == 3
        mags = [e["magnitud"] for e in fila]
        assert mags == sorted(mags, reverse=True)
        for e in fila:
            assert set(e) == {
                "feature", "valor", "impacto_shap", "direccion", "explicacion", "magnitud"
            }
            assert "{" not in e["explicacion"]
            assert e["feature"] in VARIABLES
            assert type(e["valor"]) is float and type(e["impacto_shap"]) is float
            esperado = "aumenta_riesgo" if e["impacto_shap"] > 0 else "reduce_riesgo"
            assert e["direccion"] == esperado


def test_explicar_valor_nulo_es_sin_datos(modelo_entrenado, foto):
    f = foto.with_columns(pl.lit(None, dtype=pl.Float64).alias("pagos_puntuales_3m"))
    for fila in explicar(modelo_entrenado.modelo, f, top=len(VARIABLES)):
        for e in fila:
            if e["feature"] == "pagos_puntuales_3m":
                assert e["valor"] == 0.0
                assert "sin datos suficientes" in e["explicacion"]


def test_puntuar_columnas_orden_y_nivel(modelo_entrenado, foto):
    r = modelo_entrenado
    out = puntuar(r.modelo, r.umbrales, foto)
    assert out.schema == pl.Schema(
        {
            "usuario_id": foto.schema["usuario_id"],
            "probabilidad": pl.Float64,
            "nivel": pl.Utf8,
            "facturas_pendientes": pl.Int64,
            "deuda_total": foto.schema["deuda_vencida"],
            "promedio_dias_pago": pl.Float64,
            "pagos_puntuales": foto.schema["pct_puntual_6m"],
            "total_facturas": foto.schema["total_facturas"],
            "factores": pl.List(pl.Utf8),
            "shap_json": pl.Utf8,
        }
    )
    assert out.height == foto.height
    p = out["probabilidad"].to_list()
    assert p == sorted(p, reverse=True)
    assert all(0 <= x <= 1 for x in p)
    for pi, n in zip(p, out["nivel"]):
        assert n == nivel(pi, r.umbrales)
    assert out["promedio_dias_pago"].null_count() == 0
    for factores, sj in zip(out["factores"].to_list(), out["shap_json"].to_list()):
        assert 1 <= len(factores) <= 3
        assert len(json.loads(sj)) == 3


def test_factores_sin_riesgo_destacado(modelo_entrenado, foto):
    out = puntuar(modelo_entrenado.modelo, modelo_entrenado.umbrales, foto)
    for factores, sj in zip(out["factores"].to_list(), out["shap_json"].to_list()):
        if factores == ["Sin factores de riesgo destacados"]:
            assert not any(e["direccion"] == "aumenta_riesgo" for e in json.loads(sj))
