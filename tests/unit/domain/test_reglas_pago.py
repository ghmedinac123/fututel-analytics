from datetime import date
from futuisp_analytics.domain.services import reglas_pago as R
from futuisp_analytics.domain.services.periodo_clasificador import PeriodoClasificador
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago as P


def test_precedencia_corte_7():
    assert R.periodo_por_dias(9, 7) == P.OPTIMO
    assert R.periodo_por_dias(11, 7) == P.CRITICO


def test_fronteras_estandar():
    assert [R.periodo_por_dias(d, 15) for d in (-3, 10, 11, 15, 16, 30, 31)] == \
        [P.OPTIMO, P.OPTIMO, P.ACEPTABLE, P.ACEPTABLE, P.CRITICO, P.CRITICO, P.PENDIENTE]


def test_corte_none_usa_15():
    assert R.corte_efectivo(None) == 15
    assert R.periodo_por_dias(15, None) == P.ACEPTABLE


def test_clasificar_con_corte_none_no_falla():
    r = PeriodoClasificador.clasificar("No pagado", None, date(2026, 1, 1), None, hoy=date(2026, 1, 10))
    assert r == P.EN_PLAZO


def test_pesos_y_umbrales():
    assert R.PESOS[P.OPTIMO] == 100 and R.PESOS[P.ACEPTABLE] == 75
    assert R.PESOS[P.CRITICO] == 40 and R.PESOS[P.PENDIENTE] == 0 and R.PESOS[P.SIN_PAGO] == 0
    assert R.UMBRALES_RIESGO == ((90, "BAJO"), (70, "MEDIO"), (50, "ALTO"))
