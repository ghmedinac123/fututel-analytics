from datetime import date, datetime

import pytest

from futuisp_analytics.domain.services.periodo_clasificador import PeriodoClasificador
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago

EMI = date(2026, 12, 1)
CORTE = 15


def _c(pago, estado="pagado", hoy=date(2026, 12, 17)):
    return PeriodoClasificador.clasificar(estado, pago, EMI, CORTE, hoy=hoy)


@pytest.mark.parametrize(
    "pago,esperado",
    [
        (date(2026, 12, 5), PeriodoPago.OPTIMO),
        (date(2026, 11, 28), PeriodoPago.OPTIMO),  # adelantado
        (date(2026, 12, 16), PeriodoPago.ACEPTABLE),  # 15 dias
        (date(2026, 12, 17), PeriodoPago.CRITICO),  # 16 dias
        (date(2026, 12, 31), PeriodoPago.CRITICO),  # 30 dias
        (date(2027, 1, 2), PeriodoPago.PENDIENTE),
    ],
)
def test_con_pago(pago, esperado):
    assert _c(pago) == esperado


def test_pago_datetime_adelantado():
    assert _c(datetime(2026, 11, 28, 10, 0)) == PeriodoPago.OPTIMO


def test_sin_pago_en_plazo():
    assert _c(None, "No pagado", date(2026, 12, 16)) == PeriodoPago.EN_PLAZO


def test_sin_pago_fuera_de_plazo():
    assert _c(None, "No pagado", date(2026, 12, 17)) == PeriodoPago.PENDIENTE


def test_estado_pagado_sin_fecha_no_es_en_plazo():
    assert _c(None, "pagado", date(2026, 12, 10)) == PeriodoPago.SIN_PAGO


def test_en_plazo_metadata():
    assert PeriodoPago.EN_PLAZO.descripcion == "Factura sin pagar dentro del plazo"
    assert PeriodoPago.EN_PLAZO.porcentaje_rendimiento == 0
