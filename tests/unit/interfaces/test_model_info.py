import pytest

from futuisp_analytics.interfaces.api.v1.endpoints import ml as ml_endpoints


class _StorageFalso:
    def load_model(self):
        return None, ["f1", "f2"], {"training_date": "2026-12-17", "samples_train": 10,
                                     "samples_test": 2, "churn_rate": 19.0, "solo_estandar": True}

    def list_models(self):
        return []


@pytest.mark.asyncio
async def test_model_info_expone_solo_estandar(monkeypatch):
    monkeypatch.setattr(ml_endpoints, "ModelStorage", _StorageFalso)
    info = await ml_endpoints.obtener_info_modelo()
    assert info["modelo_actual"]["dataset"]["solo_estandar"] is True
