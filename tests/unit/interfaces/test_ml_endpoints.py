"""Tests de los endpoints de churn de solo lectura (almacén en tmp_path, contactos falsos)."""
import json
from datetime import date

import polars as pl
import pytest
from fastapi.testclient import TestClient

from futuisp_analytics.infrastructure.ml.almacen_churn import AlmacenChurn
from futuisp_analytics.interfaces.api.main import app
from futuisp_analytics.infrastructure.database.connection import get_db_session
from futuisp_analytics.interfaces.api.v1.endpoints.ml import get_almacen, get_consultas
from futuisp_analytics.application.churn.consultas import ConsultasChurn

UMBRALES = {"CRÍTICO": 0.5, "ALTO": 0.3, "MEDIO": 0.1}
SHAP = [{"feature": "dias_sin_pago", "valor": 40.0, "impacto_shap": 0.8,
         "direccion": "aumenta_riesgo", "explicacion": "Lleva 40 días sin pagar",
         "magnitud": 0.8}]
META = {
    "version": "v1", "entrenado_en": "2026-12-01T00:00:00+00:00", "promovido": True,
    "motivo": "ok",
    "metricas": {"test_accuracy": 0.9, "test_precision": 0.5, "test_recall": 0.4,
                 "test_f1": 0.44, "test_roc_auc": None, "cv_roc_auc": None, "pr_auc": 0.3,
                 "precision_at_k": {"100": 0.4}, "lift_decil": 4.0, "brier": 0.02},
    "baseline": {"pr_auc": 0.1}, "regla_vieja": {"pr_auc": 0.05}, "umbrales": UMBRALES,
    "calidad": {"filas": 1000, "fotos": 10, "positivos": 20, "tasa": 0.02,
                "positivos_por_foto": {}},
    "filas_por_tramo": {"entrenamiento": 700, "calibracion": 100, "prueba": 200},
    "solo_estandar": True, "variables": ["dias_sin_pago", "zona"],
}


def _predicciones() -> pl.DataFrame:
    probs = [0.9, 0.35, 0.15, 0.12, 0.02]
    niveles = ["CRÍTICO", "ALTO", "MEDIO", "MEDIO", "BAJO"]
    return pl.DataFrame({
        "usuario_id": [1, 2, 3, 4, 5],
        "probabilidad": probs,
        "nivel": niveles,
        "facturas_pendientes": [3, 2, 1, 1, 0],
        "deuda_total": [300.0, 200.0, 100.0, 50.0, 0.0],
        "promedio_dias_pago": [30.0, 20.0, 10.0, 5.0, 1.0],
        "pagos_puntuales": [10.0, 20.0, 30.0, 40.0, 100.0],
        "total_facturas": [10, 11, 12, 13, 14],
        "factores": [["Factor A"]] * 5,
        "shap_json": [json.dumps(SHAP, ensure_ascii=False)] * 5,
    })


async def _contactos(ids: list[int]) -> pl.DataFrame:
    return pl.DataFrame({
        "id": [i for i in ids if i != 3],
        "nombre": [None if i == 2 else f"Cliente {i}" for i in ids if i != 3],
        "telefono": ["300"] * len([i for i in ids if i != 3]),
        "correo": ["a@b.c"] * len([i for i in ids if i != 3]),
        "direccion": ["Calle 1"] * len([i for i in ids if i != 3]),
    })


@pytest.fixture
def almacen(tmp_path):
    return AlmacenChurn(tmp_path)


@pytest.fixture
def client(almacen):
    app.dependency_overrides[get_almacen] = lambda: almacen
    app.dependency_overrides[get_consultas] = lambda: ConsultasChurn(almacen, _contactos)

    async def sin_bd():
        raise AssertionError("info/list no deben usar la BD")
        yield

    app.dependency_overrides[get_db_session] = sin_bd
    yield TestClient(app)  # Sin `with`: no ejecuta el lifespan.
    app.dependency_overrides.clear()


@pytest.fixture
def con_datos(almacen):
    raiz = almacen._raiz
    raiz.mkdir(parents=True)
    (raiz / "metadata.json").write_text(json.dumps([META]))
    (raiz / "ACTUAL").write_text("v1")
    almacen.guardar_predicciones(_predicciones(), date(2026, 12, 17), "v1")


def test_train_esta_retirado(client):
    r = client.post("/api/v1/ml/train/churn")
    assert r.status_code == 410
    assert "docker compose --profile jobs run --rm churn-job entrenar" in r.json()["detail"]


def test_sin_predicciones_503(client):
    for url in ("/predict/churn/1", "/predict/churn/batch", "/model/info", "/model/list"):
        r = client.get(f"/api/v1/ml{url}")
        assert r.status_code == 503, url
    assert "puntuar" in client.get("/api/v1/ml/predict/churn/1").json()["detail"]


def test_usuario_ausente_404(client, con_datos):
    r = client.get("/api/v1/ml/predict/churn/999")
    assert r.status_code == 404
    assert "fuera de la población evaluada" in r.json()["detail"]


def test_usuario_completo(client, con_datos):
    r = client.get("/api/v1/ml/predict/churn/1")
    assert r.status_code == 200
    d = r.json()
    assert d["nombre_completo"] == "Cliente 1" and d["email"] == "a@b.c"
    assert d["probabilidad_retiro"] == 90.0 and d["nivel_riesgo"] == "CRÍTICO"
    assert d["factores_principales"] == ["Factor A"]
    assert d["explicacion_shap"][0]["feature"] == "dias_sin_pago"
    assert "CONTACTAR INMEDIATAMENTE" in d["recomendacion"]
    assert d["metricas_usuario"] == {
        "facturas_pendientes": 3, "deuda_total": 300.0, "promedio_dias_pago": 30.0,
        "pagos_puntuales": 10.0, "total_facturas": 10,
    }


def test_usuario_con_nombre_nulo(client, con_datos):
    assert client.get("/api/v1/ml/predict/churn/2").json()["nombre_completo"] == "Sin nombre"


def test_usuario_sin_contacto_usa_rellenos(client, con_datos):
    d = client.get("/api/v1/ml/predict/churn/3").json()
    assert d["nombre_completo"] == "Sin nombre" and d["telefono"] == "Sin teléfono"


def test_batch_umbral_por_defecto_es_medio_y_ordena(client, con_datos):
    d = client.get("/api/v1/ml/predict/churn/batch").json()
    assert d["riesgo_minimo"] == 10.0 and d["total_en_riesgo"] == 4
    assert d["total_sin_limite"] == 4
    assert d["usuarios"][1]["nombre_completo"] == "Sin nombre"
    assert [u["usuario_id"] for u in d["usuarios"]] == [1, 2, 3, 4]


def test_batch_limit_y_umbral_explicito(client, con_datos):
    d = client.get("/api/v1/ml/predict/churn/batch?limit=2").json()
    assert [u["usuario_id"] for u in d["usuarios"]] == [1, 2]
    assert d["total_en_riesgo"] == 2 and d["total_sin_limite"] == 4
    d = client.get("/api/v1/ml/predict/churn/batch?riesgo_minimo=30").json()
    assert d["riesgo_minimo"] == 30.0 and [u["usuario_id"] for u in d["usuarios"]] == [1, 2]
    assert client.get("/api/v1/ml/predict/churn/batch?riesgo_minimo=101").status_code == 422


def test_info_incluye_metricas_heredadas_y_nuevas(client, con_datos):
    d = client.get("/api/v1/ml/model/info").json()
    m = d["modelo_actual"]["metricas"]
    assert m["test_accuracy"] == 0.9 and m["test_roc_auc"] is None and m["cv_roc_auc"] is None
    assert m["pr_auc"] == 0.3 and m["lift_decil"] == 4.0 and m["brier"] == 0.02
    assert m["baseline"] == {"pr_auc": 0.1} and m["promovido"] is True
    assert m["umbrales_nivel"] == UMBRALES and m["calidad"]["filas"] == 1000
    assert d["modelo_actual"]["dataset"]["solo_estandar"] is True
    assert d["modelo_actual"]["dataset"]["poblacion"] == "estandar"
    assert d["modelo_actual"]["dataset"]["churn_rate"] == 2.0
    assert d["modelo_actual"]["dataset"]["samples_train"] == 700
    assert d["modelo_actual"]["dataset"]["samples_test"] == 200
    assert d["modelo_actual"]["features_count"] == 2 and d["features"] == META["variables"]


def test_listar_modelos(client, con_datos):
    d = client.get("/api/v1/ml/model/list").json()
    assert d["total_modelos"] == 1
    assert d["modelos"][0] == {
        "model_name": "v1", "saved_at": META["entrenado_en"],
        "test_accuracy": 0.9, "test_roc_auc": None,
    }


def test_error_interno_no_expone_detalle(almacen):
    async def roto(ids):
        raise RuntimeError("secreto-interno")

    almacen._raiz.mkdir(parents=True)
    (almacen._raiz / "metadata.json").write_text(json.dumps([META]))
    almacen.guardar_predicciones(_predicciones(), date(2026, 12, 17), "v1")
    app.dependency_overrides[get_consultas] = lambda: ConsultasChurn(almacen, roto)
    try:
        r = TestClient(app).get("/api/v1/ml/predict/churn/1")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 500 and "secreto" not in r.text


def test_info_version_antigua_sin_filas_por_tramo(client, almacen, con_datos, caplog):
    meta = {k: v for k, v in META.items() if k != "filas_por_tramo"}
    (almacen._raiz / "metadata.json").write_text(json.dumps([meta]))
    with caplog.at_level("WARNING"):
        d = client.get("/api/v1/ml/model/info").json()
    assert d["modelo_actual"]["dataset"]["samples_train"] == 0
    assert "filas_por_tramo" in caplog.text


class _Resultado:
    def keys(self):
        return ["id", "nombre", "telefono", "movil", "correo", "direccion"]

    def fetchall(self):
        return [(1, "Ana", "111", "300", "a@x.com", "Calle 9")]


class _SesionFalsa:
    async def execute(self, query, params=None):
        return _Resultado()


def test_cableado_de_produccion(almacen, con_datos):
    async def sesion():
        yield _SesionFalsa()

    app.dependency_overrides[get_almacen] = lambda: almacen
    app.dependency_overrides[get_db_session] = sesion
    try:
        r = TestClient(app).get("/api/v1/ml/predict/churn/1")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    assert r.json()["nombre_completo"] == "Ana" and r.json()["telefono"] == "300"


def test_parquet_ausente_503(client, almacen, con_datos):
    (almacen._raiz / "predicciones" / "2026-12-17.parquet").unlink()
    assert client.get("/api/v1/ml/predict/churn/1").status_code == 503
    assert client.get("/api/v1/ml/predict/churn/batch").status_code == 503


def test_ultima_corrupta_503(client, almacen, con_datos):
    (almacen._raiz / "predicciones" / "ULTIMA").write_text("{no es json")
    assert client.get("/api/v1/ml/predict/churn/batch").status_code == 503


def test_metadata_corrupta_503(client, almacen, con_datos):
    (almacen._raiz / "metadata.json").write_text("[{corrupto")
    assert client.get("/api/v1/ml/model/info").status_code == 503
    assert client.get("/api/v1/ml/model/list").status_code == 503
    assert client.get("/api/v1/ml/predict/churn/batch").status_code == 503


def test_info_poblacion_del_modelo_con_metadata_nueva(client, almacen, con_datos):
    meta = {**META, "poblacion": "con_gracia", "solo_estandar": False}
    (almacen._raiz / "metadata.json").write_text(json.dumps([meta]))
    d = client.get("/api/v1/ml/model/info").json()
    assert d["modelo_actual"]["dataset"]["poblacion"] == "con_gracia"
    assert d["modelo_actual"]["dataset"]["solo_estandar"] is False


def test_batch_acepta_poblacion_ignorada(client, con_datos):
    assert client.get("/api/v1/ml/predict/churn/batch?poblacion=todos").status_code == 200
