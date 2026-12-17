import joblib
import numpy as np
import polars as pl
import pytest

from futuisp_analytics.application.churn.calidad import DatasetInvalido
from futuisp_analytics.application.churn.entrenamiento import entrenar, particionar


def test_particion_exacta(dataset_sintetico):
    p = particionar(dataset_sintetico)
    assert [len(p[k]) for k in ("entrenamiento", "calibracion", "hueco", "prueba")] == [7, 3, 2, 4]
    todas = [f for k in p for f in p[k]]
    assert len(todas) == len(set(todas)) == 16
    assert max(p["entrenamiento"]) < min(p["calibracion"]) < min(p["hueco"]) < min(p["prueba"])


def test_modelo_supera_ruido(dataset_sintetico):
    r = entrenar(dataset_sintetico)
    prueba = dataset_sintetico.filter(pl.col("T").is_in(r.particion["prueba"]))
    assert r.metricas_modelo["pr_auc"] > prueba["y"].mean()
    assert r.metricas_modelo["positivos"] >= 60
    assert r.promovido, r.motivo
    assert r.importancias[0]["importance"] >= r.importancias[-1]["importance"]
    assert sum(i["importance"] for i in r.importancias) == pytest.approx(1.0)


def test_probabilidades_calibradas_en_0_1(dataset_sintetico):
    r = entrenar(dataset_sintetico)
    prob = r.modelo.predecir(dataset_sintetico)
    assert prob.min() >= 0.0 and prob.max() <= 1.0
    assert r.umbrales["ALTO"] > 0


def test_prueba_no_usada(dataset_sintetico):
    r1 = entrenar(dataset_sintetico)
    prueba = r1.particion["prueba"]
    rng = np.random.default_rng(0)
    alterado = dataset_sintetico.with_columns(
        pl.when(pl.col("T").is_in(prueba))
        .then(pl.Series(rng.integers(0, 2, dataset_sintetico.height)).cast(pl.Int8))
        .otherwise(pl.col("y"))
        .alias("y")
    )
    r2 = entrenar(alterado)
    entrenamiento = dataset_sintetico.filter(pl.col("T").is_in(r1.particion["entrenamiento"]))
    np.testing.assert_array_equal(
        r1.modelo.predecir(entrenamiento), r2.modelo.predecir(entrenamiento)
    )


def test_pocas_fotos_invalido(dataset_sintetico):
    pocas = dataset_sintetico.filter(pl.col("T") < sorted(dataset_sintetico["T"].unique())[12])
    with pytest.raises(DatasetInvalido):
        entrenar(pocas)


def test_serializable_joblib(dataset_sintetico, tmp_path):
    r = entrenar(dataset_sintetico)
    ruta = tmp_path / "m.joblib"
    joblib.dump(r.modelo, ruta)
    cargado = joblib.load(ruta)
    np.testing.assert_allclose(cargado.predecir(dataset_sintetico), r.modelo.predecir(dataset_sintetico))


def test_optuna_pocos_trials(dataset_sintetico):
    r = entrenar(dataset_sintetico, optuna_trials=2)
    assert set(r.params) >= {"max_depth", "learning_rate"}
