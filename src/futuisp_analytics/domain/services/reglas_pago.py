"""Reglas de pago: única fuente de verdad (días, pesos y umbrales de riesgo).

Con d = días entre emisión y pago (d=0 es el día de emisión) y s = días de
suspensión (desfase de vencimiento + días de corte automático):

| Período   | Condición                                                    |
|-----------|--------------------------------------------------------------|
| ÓPTIMO    | d < 10 y d <= s (días 1 a 10 con el de emisión, o adelantado) |
| ACEPTABLE | d <= s (del día 11 hasta el día de suspensión incluido)      |
| CRÍTICO   | d <= s + 14                                                  |
| PENDIENTE | en otro caso                                                 |
"""
import calendar
from datetime import date

from futuisp_analytics.domain.services.politica_cliente_estandar import (
    PoliticaClienteEstandar,
)
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

DIAS_OPTIMO = 10
DIA_PAGO_DEFECTO = PoliticaClienteEstandar.DIA_PAGO
DIA_CORTE_DEFECTO = PoliticaClienteEstandar.DIAS_CORTE
VENCIMIENTO_MAX_DIAS = 31
DIAS_CRITICO_TRAS_SUSPENSION = 14

# Obsoletos, se conservan solo por compatibilidad hasta la Task 2.
DIA_OPTIMO_MAX = 10  # obsoleto: lo eliminan las tasks 2 y 6
DIA_LIMITE_CRITICO = 30  # obsoleto: lo elimina la task 2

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


def diapago_efectivo(diapago: int | None) -> int:
    """Día de pago a usar; nulo o <= 0 se trata como el del cliente estándar (2)."""
    return DIA_PAGO_DEFECTO if diapago is None or diapago <= 0 else diapago


def desfase_vencimiento(
    dif_vencimiento: int | None, diapago: int | None, dia_emision: int, dias_mes: int
) -> int:
    """Días entre emisión y vencimiento.

    Se usa `dif_vencimiento` si es válido (0..VENCIMIENTO_MAX_DIAS); si no, se
    deriva del día de pago acotado al fin del mes de emisión (mínimo 0).
    """
    if dif_vencimiento is not None and 0 <= dif_vencimiento <= VENCIMIENTO_MAX_DIAS:
        return dif_vencimiento
    return max(min(diapago_efectivo(diapago), dias_mes) - dia_emision, 0)


def dias_suspension(
    dif_vencimiento: int | None,
    diapago: int | None,
    dia_emision: int,
    dias_mes: int,
    corte: int | None,
) -> int:
    """Días desde la emisión hasta la suspensión: desfase de vencimiento + corte."""
    return desfase_vencimiento(dif_vencimiento, diapago, dia_emision, dias_mes) + corte_efectivo(corte)


def dias_suspension_de_fechas(
    emitido: date, vencimiento: date | None, diapago: int | None, corte: int | None
) -> int:
    """Igual que `dias_suspension`, partiendo de las fechas de la factura."""
    dif = None if vencimiento is None else (vencimiento - emitido).days
    dias_mes = calendar.monthrange(emitido.year, emitido.month)[1]
    return dias_suspension(dif, diapago, emitido.day, dias_mes, corte)


def periodo_de_pago(dias_pago: int, dias_susp: int) -> PeriodoPago:
    """Clasifica un pago hecho `dias_pago` días tras la emisión (ver tabla del módulo)."""
    if dias_pago <= dias_susp:
        return PeriodoPago.OPTIMO if dias_pago < DIAS_OPTIMO else PeriodoPago.ACEPTABLE
    if dias_pago <= dias_susp + DIAS_CRITICO_TRAS_SUSPENSION:
        return PeriodoPago.CRITICO
    return PeriodoPago.PENDIENTE


def dias_mora(dias_pago: int, dias_susp: int) -> int:
    """Días de pago posteriores a la suspensión (0 si pagó a tiempo)."""
    return max(dias_pago - dias_susp, 0)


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


def puntos_ponderados(
    optimas: int, aceptables: int, criticas: int, pendientes: int
) -> int:
    """Suma de puntos de las facturas según PESOS."""
    return (
        optimas * PESOS[PeriodoPago.OPTIMO]
        + aceptables * PESOS[PeriodoPago.ACEPTABLE]
        + criticas * PESOS[PeriodoPago.CRITICO]
        + pendientes * PESOS[PeriodoPago.PENDIENTE]
    )


def score_centesimas(puntos: int, total: int) -> int:
    """Score en centésimas, redondeo half-up con aritmética entera (total > 0)."""
    return (puntos * 200 + total) // (2 * total)
