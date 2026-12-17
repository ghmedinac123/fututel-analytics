"""Entrenamiento temporal del churn: XGBoost calibrado y evaluado contra la línea base."""
import logging
from dataclasses import dataclass
from datetime import date

import numpy as np
import polars as pl
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score

from futuisp_analytics.application.churn.calidad import DatasetInvalido
from futuisp_analytics.application.churn.evaluacion import (
    decidir_promocion,
    metricas,
    puntaje_baseline,
    puntaje_regla_vieja,
    umbrales_nivel,
)
from futuisp_analytics.application.churn.variables import VARIABLES

logger = logging.getLogger(__name__)

N_PRUEBA = 4
N_HUECO = 2
N_CALIBRACION = 3
MIN_FOTOS_ENTRENAMIENTO = 6
EPS_LOGIT = 1e-6

PARAMS_DEFECTO: dict = {
    "max_depth": 4,
    "n_estimators": 300,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 5,
}


def particionar(dataset: pl.DataFrame) -> dict[str, list[date]]:
    """Reparte las fotos ordenadas: entrenamiento, calibración, hueco y prueba.

    No hay embargo entre entrenamiento y calibración (la etiqueta de las últimas fotos de
    entrenamiento puede solaparse con la calibración); sí hay un hueco de 2 fotos antes de prueba.
    """
    fotos = sorted(dataset["T"].unique().to_list())
    n_train = len(fotos) - N_PRUEBA - N_HUECO - N_CALIBRACION
    if n_train < MIN_FOTOS_ENTRENAMIENTO:
        raise DatasetInvalido(
            f"Fotos de entrenamiento insuficientes: {max(n_train, 0)} < "
            f"{MIN_FOTOS_ENTRENAMIENTO} ({len(fotos)} fotos en total)"
        )
    c0 = n_train
    h0 = c0 + N_CALIBRACION
    p0 = h0 + N_HUECO
    return {
        "entrenamiento": fotos[:c0],
        "calibracion": fotos[c0:h0],
        "hueco": fotos[h0:p0],
        "prueba": fotos[p0:],
    }


def _matriz(df: pl.DataFrame) -> np.ndarray:
    return df.select(VARIABLES).cast(pl.Float64).to_numpy()


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS_LOGIT, 1 - EPS_LOGIT)
    return np.log(p / (1 - p)).reshape(-1, 1)


class ModeloChurn:
    """XGBoost más calibración Platt sobre el logit (monótona: preserva el ranking).

    Serializable con joblib.
    """

    def __init__(self, clasificador: xgb.XGBClassifier, calibrador: LogisticRegression):
        self._clasificador = clasificador
        self._calibrador = calibrador

    @property
    def booster(self) -> xgb.Booster:
        """Booster subyacente (para SHAP)."""
        return self._clasificador.get_booster()

    def predecir(self, df: pl.DataFrame) -> np.ndarray:
        """Probabilidad calibrada (0-1) de retiro a 60 días."""
        crudo = self._clasificador.predict_proba(_matriz(df))[:, 1]
        return self._calibrador.predict_proba(_logit(crudo))[:, 1]


@dataclass
class ResultadoEntrenamientoChurn:
    """Resultado del entrenamiento: modelo, métricas, niveles y decisión de promoción."""

    modelo: ModeloChurn
    particion: dict[str, list[date]]
    metricas_modelo: dict
    metricas_baseline: dict
    metricas_regla_vieja: dict
    umbrales: dict[str, float]
    promovido: bool
    motivo: str
    params: dict
    importancias: list[dict]


def _tramo(dataset: pl.DataFrame, fotos: list[date]) -> pl.DataFrame:
    return dataset.filter(pl.col("T").is_in(fotos))


def _clasificador(params: dict, scale_pos_weight: float, n_jobs: int, semilla: int):
    return xgb.XGBClassifier(
        tree_method="hist",
        n_jobs=n_jobs,
        scale_pos_weight=scale_pos_weight,
        eval_metric="aucpr",
        random_state=semilla,
        **params,
    )


def _buscar_params(
    train: pl.DataFrame,
    calib: pl.DataFrame,
    spw: float,
    n_jobs: int,
    trials: int,
    timeout_s: int,
    semilla: int,
) -> dict:
    """Busca hiperparámetros con Optuna maximizando PR-AUC en calibración."""
    import optuna

    optuna.logging.set_verbosity(optuna.logging.CRITICAL)
    x_tr, y_tr = _matriz(train), train["y"].to_numpy()
    x_ca, y_ca = _matriz(calib), calib["y"].to_numpy()

    def objetivo(trial: "optuna.Trial") -> float:
        params = {
            "max_depth": trial.suggest_int("max_depth", 2, 6),
            "n_estimators": trial.suggest_int("n_estimators", 100, 400),
            "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.2, log=True),
            "subsample": trial.suggest_float("subsample", 0.6, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
            "min_child_weight": trial.suggest_int("min_child_weight", 1, 20),
        }
        clf = _clasificador(params, spw, n_jobs, semilla).fit(x_tr, y_tr)
        return float(average_precision_score(y_ca, clf.predict_proba(x_ca)[:, 1]))

    estudio = optuna.create_study(
        direction="maximize", sampler=optuna.samplers.TPESampler(seed=semilla)
    )
    estudio.optimize(objetivo, n_trials=trials, timeout=timeout_s)
    return {**PARAMS_DEFECTO, **estudio.best_params}


def _normalizar(puntaje: np.ndarray) -> np.ndarray:
    """Min-max a [0, 1]; ceros si el puntaje es constante."""
    rango = puntaje.max() - puntaje.min()
    if rango == 0:
        return np.zeros_like(puntaje, dtype=float)
    return (puntaje - puntaje.min()) / rango


def _solo_ranking(m: dict) -> dict:
    """Conserva solo las métricas de ranking (el puntaje heredado no es probabilístico)."""
    return {k: m[k] for k in ("pr_auc", "roc_auc", "precision_at_k", "lift_decil", "positivos")}


def _importancias(clf: xgb.XGBClassifier) -> list[dict]:
    valores = np.asarray(clf.feature_importances_, dtype=float)
    total = valores.sum()
    if total > 0:
        valores = valores / total
    pares = sorted(zip(VARIABLES, valores), key=lambda p: p[1], reverse=True)
    return [{"feature": f, "importance": float(v)} for f, v in pares]


def entrenar(
    dataset: pl.DataFrame,
    n_jobs: int = 2,
    optuna_trials: int = 0,
    optuna_timeout_s: int = 600,
    semilla: int = 42,
) -> ResultadoEntrenamientoChurn:
    """Entrena con las fotos antiguas, calibra, evalúa en prueba y decide la promoción."""
    dataset = dataset.sort(["T", "usuario_id"])
    particion = particionar(dataset)
    train = _tramo(dataset, particion["entrenamiento"])
    calib = _tramo(dataset, particion["calibracion"])
    prueba = _tramo(dataset, particion["prueba"])

    y_tr = train["y"].to_numpy()
    y_ca = calib["y"].to_numpy()
    if y_tr.sum() == 0 or y_ca.sum() == 0:
        raise DatasetInvalido("El tramo de entrenamiento o el de calibración no tiene positivos")
    positivos = int(y_tr.sum())
    spw = float((len(y_tr) - positivos) / positivos)

    if optuna_trials > 0:
        params = _buscar_params(
            train, calib, spw, n_jobs, optuna_trials, optuna_timeout_s, semilla
        )
    else:
        params = dict(PARAMS_DEFECTO)

    clf = _clasificador(params, spw, n_jobs, semilla).fit(_matriz(train), y_tr)
    clf.get_booster().feature_names = list(VARIABLES)
    calibrador = LogisticRegression(C=1e6, max_iter=1000).fit(
        _logit(clf.predict_proba(_matriz(calib))[:, 1]), y_ca
    )
    modelo = ModeloChurn(clf, calibrador)

    umbrales = umbrales_nivel(float(y_ca.mean()))
    m_modelo = metricas(prueba, modelo.predecir(prueba), umbrales["ALTO"])
    m_base = _solo_ranking(
        metricas(prueba, _normalizar(puntaje_baseline(prueba)), umbrales["ALTO"])
    )
    m_vieja = _solo_ranking(
        metricas(prueba, _normalizar(puntaje_regla_vieja(prueba)), umbrales["ALTO"])
    )
    promovido, motivo = decidir_promocion(m_modelo, m_base)
    logger.info("Entrenamiento churn: promovido=%s (%s)", promovido, motivo)

    return ResultadoEntrenamientoChurn(
        modelo=modelo,
        particion=particion,
        metricas_modelo=m_modelo,
        metricas_baseline=m_base,
        metricas_regla_vieja=m_vieja,
        umbrales=umbrales,
        promovido=promovido,
        motivo=motivo,
        params=params,
        importancias=_importancias(clf),
    )
