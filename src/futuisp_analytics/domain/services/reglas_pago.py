"""Reglas de pago: única fuente de verdad (días, pesos y umbrales de riesgo)."""
from futuisp_analytics.domain.services.politica_cliente_estandar import (
    PoliticaClienteEstandar,
)
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

DIA_OPTIMO_MAX = 10
DIA_LIMITE_CRITICO = 30
DIA_CORTE_DEFECTO = PoliticaClienteEstandar.DIAS_CORTE

PESOS: dict[PeriodoPago, int] = {
    PeriodoPago.OPTIMO: 100,
    PeriodoPago.ACEPTABLE: 75,
    PeriodoPago.CRITICO: 40,
    PeriodoPago.PENDIENTE: 0,
    PeriodoPago.SIN_PAGO: 0,
}

# (score mínimo, nivel), de mayor a menor.
UMBRALES_RIESGO: tuple[tuple[float, str], ...] = ((90, "BAJO"), (70, "MEDIO"), (50, "ALTO"))
RIESGO_MINIMO = "CRITICO"


def corte_efectivo(corte: int | None) -> int:
    """Día de corte a usar; sin dato se asume el del cliente estándar."""
    return DIA_CORTE_DEFECTO if corte is None else corte


def periodo_por_dias(dias: int, corte: int | None) -> PeriodoPago:
    """Clasifica un pago según los días transcurridos desde la emisión."""
    corte = corte_efectivo(corte)
    if dias <= DIA_OPTIMO_MAX:  # incluye pagos adelantados (< 0)
        return PeriodoPago.OPTIMO
    if dias <= corte:
        return PeriodoPago.ACEPTABLE
    if dias <= DIA_LIMITE_CRITICO:
        return PeriodoPago.CRITICO
    return PeriodoPago.PENDIENTE
