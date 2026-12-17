from futuisp_analytics.interfaces.api.v1.schemas.ml import DatasetInfo


def test_dataset_info_acepta_solo_estandar():
    d = DatasetInfo(samples_train=1, samples_test=1, churn_rate=1.0, solo_estandar=True)
    assert d.solo_estandar is True


def test_dataset_info_solo_estandar_opcional():
    d = DatasetInfo(samples_train=1, samples_test=1, churn_rate=1.0)
    assert d.solo_estandar is None
