"""Evaluación del churn: métricas por foto, línea base, niveles y puerta de promoción."""
import math

import numpy as np
import polars as pl
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    precision_recall_fscore_support,
    roc_auc_score,
)

KS: tuple[int, ...] = (50, 100, 200)
MIN_POSITIVOS = 60
TOLERANCIA_P100 = 0.01  # 1 cliente por cada 100 en el top 100
_EPS = 1e-9  # holgura para comparar flotantes

RECOMENDACIONES: dict[str, str] = {
    "CRÍTICO": "🔴 CONTACTAR INMEDIATAMENTE - Riesgo extremo de pérdida",
    "ALTO": "🟠 Contactar en 24-48 horas - Ofrecer plan de pagos",
    "MEDIO": "🟡 Monitorear de cerca - Enviar recordatorio de pago",
    "BAJO": "🟢 Seguimiento rutinario",
}


def _vencidas_y_dias(df: pl.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    venc = df["facturas_vencidas"].fill_null(0).to_numpy().astype(float)
    dias = df["dias_sin_pago"].fill_null(0).to_numpy().astype(float)
    return venc, dias


def puntaje_baseline(df: pl.DataFrame) -> np.ndarray:
    """Puntaje de la línea base: facturas vencidas y, a igualdad, días sin pago."""
    venc, dias = _vencidas_y_dias(df)
    return venc * 1000 + dias


def puntaje_regla_vieja(df: pl.DataFrame) -> np.ndarray:
    """Regla con la que se etiquetó el modelo viejo (>=3 vencidas y >60 días sin pago)."""
    venc, dias = _vencidas_y_dias(df)
    return ((venc >= 3) & (dias > 60)) * 1_000_000 + venc * 1000 + dias


def _indices_por_foto(df: pl.DataFrame) -> list[np.ndarray]:
    fotos = df["T"].to_numpy()
    orden = np.argsort(fotos, kind="stable")
    cortes = np.flatnonzero(fotos[orden][1:] != fotos[orden][:-1]) + 1
    return np.split(orden, cortes)


def _ordenar_desc(puntaje: np.ndarray) -> np.ndarray:
    return np.argsort(-puntaje, kind="stable")


def precision_at_k(df: pl.DataFrame, puntaje: np.ndarray, k: int) -> float:
    """Media por foto de la fracción de positivos entre los k de mayor puntaje.

    Los empates se desempatan por el orden de filas: el llamador entrega el dataset
    ordenado por (T, usuario_id).
    """
    y = df["y"].to_numpy()
    valores = []
    for idx in _indices_por_foto(df):
        top = idx[_ordenar_desc(puntaje[idx])][:k]
        valores.append(float(y[top].mean()))
    return float(np.mean(valores)) if valores else 0.0


def lift_decil(df: pl.DataFrame, puntaje: np.ndarray) -> float:
    """Media por foto de la tasa en el decil superior sobre la tasa de la foto.

    Las fotos sin positivos se omiten (la tasa base es 0); sin ninguna, devuelve 0.0.
    Los empates se desempatan por el orden de filas (dataset ordenado por T, usuario_id).
    """
    y = df["y"].to_numpy()
    valores = []
    for idx in _indices_por_foto(df):
        tasa = float(y[idx].mean())
        if tasa == 0.0:
            continue
        n_top = max(1, math.ceil(len(idx) * 0.1))
        top = idx[_ordenar_desc(puntaje[idx])][:n_top]
        valores.append(float(y[top].mean()) / tasa)
    return float(np.mean(valores)) if valores else 0.0


def _auc_o_none(y: np.ndarray, prob: np.ndarray) -> float | None:
    if len(np.unique(y)) < 2:
        return None
    return float(roc_auc_score(y, prob))


def _auc_medio_por_foto(df: pl.DataFrame, prob: np.ndarray) -> float | None:
    """Media de ROC-AUC por foto, ignorando las de una sola clase (None si ninguna sirve)."""
    y = df["y"].to_numpy()
    aucs = [_auc_o_none(y[i], prob[i]) for i in _indices_por_foto(df)]
    validos = [a for a in aucs if a is not None]
    return float(np.mean(validos)) if validos else None


def metricas(df: pl.DataFrame, prob: np.ndarray, umbral_alto: float) -> dict:
    """Métricas sobre todo el tramo y por foto, más las heredadas con prob >= umbral_alto.

    roc_auc, test_roc_auc y cv_roc_auc valen None cuando no están definidos (sin dos clases).
    Lanza ValueError si el tramo está vacío.
    """
    if df.height == 0:
        raise ValueError("tramo vacío")
    y = df["y"].to_numpy()
    pred = (prob >= umbral_alto).astype(int)
    precision, recall, f1, _ = precision_recall_fscore_support(
        y, pred, average="binary", pos_label=1, zero_division=0
    )
    roc = _auc_o_none(y, prob)
    return {
        "pr_auc": float(average_precision_score(y, prob)) if y.any() else 0.0,
        "roc_auc": roc,
        "brier": float(brier_score_loss(y, prob)),
        "precision_at_k": {str(k): precision_at_k(df, prob, k) for k in KS},
        "lift_decil": lift_decil(df, prob),
        "positivos": int(y.sum()),
        "test_accuracy": float((pred == y).mean()),
        "test_precision": float(precision),
        "test_recall": float(recall),
        "test_f1": float(f1),
        "test_roc_auc": roc,
        "cv_roc_auc": _auc_medio_por_foto(df, prob),
    }


def umbrales_nivel(tasa_base: float) -> dict[str, float]:
    """Umbrales de nivel como múltiplos de la tasa base."""
    return {"CRÍTICO": 5 * tasa_base, "ALTO": 3 * tasa_base, "MEDIO": 1.5 * tasa_base}


def nivel(p: float, umbrales: dict[str, float]) -> str:
    """Nivel de riesgo de una probabilidad."""
    for nombre in ("CRÍTICO", "ALTO", "MEDIO"):
        if p >= umbrales[nombre]:
            return nombre
    return "BAJO"


def decidir_promocion(
    m_modelo: dict, m_baseline: dict, min_positivos: int = MIN_POSITIVOS
) -> tuple[bool, str]:
    """Puerta de promoción.

    Promueve solo si positivos >= min_positivos, pr_auc >= la de la línea base,
    lift_decil >= el de la línea base y precision@100 >= el de la línea base
    menos TOLERANCIA_P100. Devuelve (promovido, motivo legible).
    """
    if m_modelo["positivos"] < min_positivos:
        return False, f"Pocos positivos de prueba ({m_modelo['positivos']} < {min_positivos})"
    if m_modelo["pr_auc"] < m_baseline["pr_auc"] - _EPS:
        return False, (
            f"PR-AUC del modelo ({m_modelo['pr_auc']:.3f}) menor que la línea base "
            f"({m_baseline['pr_auc']:.3f})"
        )
    if m_modelo["lift_decil"] < m_baseline["lift_decil"] - _EPS:
        return False, (
            f"Lift del decil del modelo ({m_modelo['lift_decil']:.2f}) menor que la "
            f"línea base ({m_baseline['lift_decil']:.2f})"
        )
    p_mod = m_modelo["precision_at_k"]["100"]
    p_min = m_baseline["precision_at_k"]["100"] - TOLERANCIA_P100
    if p_mod < p_min - _EPS:
        return False, (
            f"Precisión@100 del modelo ({p_mod:.3f}) menor que la mínima admitida "
            f"({p_min:.3f} = línea base menos {TOLERANCIA_P100:.2f})"
        )
    return True, (
        "El modelo supera a la línea base en PR-AUC y lift, y su precisión@100 "
        f"está dentro de la tolerancia de {TOLERANCIA_P100:.2f}"
    )
