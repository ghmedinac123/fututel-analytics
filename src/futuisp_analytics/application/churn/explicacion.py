"""Explicaciones SHAP en español para el riesgo de retiro de cada cliente."""
import numpy as np
import polars as pl
import shap

from futuisp_analytics.application.churn.entrenamiento import ModeloChurn, matriz
from futuisp_analytics.application.churn.variables import VARIABLES

TEXTOS: dict[str, str] = {
    "facturas_vencidas": "Tiene {v:.0f} factura(s) vencida(s) sin pagar",
    "deuda_vencida_ratio": "La deuda vencida equivale a {v:.2f} veces su factura habitual",
    "dias_sin_pago": "Lleva {v:.0f} días sin pagar",
    "pagos_puntuales_3m": "Hizo {v:.0f} pago(s) puntual(es) en los últimos 3 meses",
    "pagos_puntuales_6m": "Hizo {v:.0f} pago(s) puntual(es) en los últimos 6 meses",
    "pagos_tardios_3m": "Hizo {v:.0f} pago(s) tardío(s) en los últimos 3 meses",
    "pagos_tardios_6m": "Hizo {v:.0f} pago(s) tardío(s) en los últimos 6 meses",
    "promedio_dias_pago_6m": "Tarda en promedio {v:.0f} días en pagar (últimos 6 meses)",
    "tendencia_dias_pago": "Tarda {v:+.0f} días más en pagar que hace 3-6 meses",
    "monto_promedio_6m": "Su factura promedio de 6 meses es de {v:.2f}",
    "ratio_ultimo_monto": "Su última factura es {v:.2f} veces su monto habitual",
    "antiguedad_meses": "Antigüedad de {v:.0f} meses",
    "tickets_30d": "Tiene {v:.0f} ticket(s) de soporte en los últimos 30 días",
    "tickets_90d": "Tiene {v:.0f} ticket(s) de soporte en los últimos 90 días",
    "mes": "Mes {v:.0f} del año",
    "zona": "Zona {v:.0f}",
}
SIN_FACTORES = "Sin factores de riesgo destacados"
NO_ACCIONABLES = frozenset({"mes", "zona"})
AUMENTA, REDUCE = "aumenta_riesgo", "reduce_riesgo"


def _texto(feature: str, valor: float, nulo: bool) -> str:
    if nulo:
        return f"{feature.replace('_', ' ').capitalize()}: sin datos suficientes"
    return TEXTOS[feature].format(v=valor)


def contribuciones(modelo: ModeloChurn, df: pl.DataFrame) -> list[list[dict]]:
    """Contribuciones de todas las variables por fila, de mayor a menor |impacto| (SHAP en lote)."""
    if df.is_empty():
        return []
    x = matriz(df)
    shap_vals = shap.TreeExplainer(modelo.booster).shap_values(x)
    filas = []
    for valores, impactos in zip(x, np.asarray(shap_vals)):
        fila = []
        for j in np.argsort(-np.abs(impactos), kind="stable"):
            nulo = bool(np.isnan(valores[j]))
            valor = 0.0 if nulo else round(float(valores[j]), 4)
            impacto = round(float(impactos[j]), 4)
            fila.append(
                {
                    "feature": VARIABLES[j],
                    "valor": valor,
                    "impacto_shap": impacto,
                    "direccion": AUMENTA if impacto > 0 else REDUCE,
                    "explicacion": _texto(VARIABLES[j], valor, nulo),
                    "magnitud": abs(impacto),
                }
            )
        filas.append(fila)
    return filas


def explicar(modelo: ModeloChurn, df: pl.DataFrame, top: int = 3) -> list[list[dict]]:
    """Las `top` variables que más pesan en la probabilidad de cada fila."""
    return [fila[:top] for fila in contribuciones(modelo, df)]


def factores(fila: list[dict], top: int = 3) -> list[str]:
    """Textos de las `top` variables accionables que más aumentan el riesgo."""
    textos = [
        e["explicacion"]
        for e in fila
        if e["direccion"] == AUMENTA and e["feature"] not in NO_ACCIONABLES
    ][:top]
    return textos or [SIN_FACTORES]
