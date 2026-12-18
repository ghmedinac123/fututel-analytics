from datetime import date, datetime

import pytest

from futuisp_analytics.domain.services.periodo_clasificador import PeriodoClasificador
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

EMI = date(2026, 12, 1)
DIAS_SUSP = 16  # vence día 2 + corte 15


def _c(pago, estado="pagado", hoy=date(2026, 12, 17)):
    return PeriodoClasificador.clasificar(estado, pago, EMI, DIAS_SUSP, hoy=hoy)


@pytest.mark.parametrize(
    "pago,esperado",
    [
        (date(2026, 12, 5), PeriodoPago.OPTIMO),
        (date(2026, 11, 28), PeriodoPago.OPTIMO),  # adelantado
        (date(2026, 12, 10), PeriodoPago.OPTIMO),  # 9 días (día 10)
        (date(2026, 12, 11), PeriodoPago.ACEPTABLE),  # 10 días (día 11)
        (date(2026, 12, 17), PeriodoPago.ACEPTABLE),  # 16 días (día de suspensión)
        (date(2026, 12, 18), PeriodoPago.CRITICO),  # 17 días
        (date(2026, 12, 31), PeriodoPago.CRITICO),  # 30 días
        (date(2027, 1, 1), PeriodoPago.PENDIENTE),  # 31 días
    ],
)
def test_con_pago(pago, esperado):
    assert _c(pago) == esperado


def test_pago_datetime_adelantado():
    assert _c(datetime(2026, 11, 28, 10, 0)) == PeriodoPago.OPTIMO


def test_sin_pago_en_plazo():
    assert _c(None, "No pagado", date(2026, 12, 17)) == PeriodoPago.EN_PLAZO


def test_sin_pago_fuera_de_plazo():
    assert _c(None, "No pagado", date(2026, 12, 18)) == PeriodoPago.PENDIENTE


def test_estado_pagado_sin_fecha_no_es_en_plazo():
    assert _c(None, "pagado", date(2026, 12, 10)) == PeriodoPago.SIN_PAGO


def test_en_plazo_metadata():
    assert PeriodoPago.EN_PLAZO.descripcion == "Factura sin pagar dentro del plazo"
    assert PeriodoPago.EN_PLAZO.porcentaje_rendimiento == 0


def test_gracia_especial_en_plazo():
    emi = date(2026, 12, 1)
    assert PeriodoClasificador.clasificar("No pagado", None, emi, 25, hoy=date(2026, 12, 26)) == PeriodoPago.EN_PLAZO
    assert PeriodoClasificador.clasificar("No pagado", None, emi, 25, hoy=date(2026, 12, 27)) == PeriodoPago.PENDIENTE
