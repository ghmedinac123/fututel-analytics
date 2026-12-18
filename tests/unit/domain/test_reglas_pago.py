from datetime import date
from futuisp_analytics.domain.services import reglas_pago as R
from futuisp_analytics.domain.services.periodo_clasificador import PeriodoClasificador
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago as P


def test_estandar_mismos_periodos_que_antes():
    s = R.dias_suspension(1, 2, 1, 31, 15)          # emite día 1, vence día 2, corte 15
    assert s == 16
    assert [R.periodo_de_pago(d, s) for d in (-3, 9, 10, 15, 16, 17, 30, 31)] == \
        [P.OPTIMO, P.OPTIMO, P.ACEPTABLE, P.ACEPTABLE, P.ACEPTABLE, P.CRITICO, P.CRITICO, P.PENDIENTE]


def test_gracia_especial_usa_su_suspension():
    s = R.dias_suspension(2, 3, 1, 31, 23)          # vence día 3, se suspende el 26
    assert s == 25
    assert R.periodo_de_pago(25, s) == P.ACEPTABLE  # pagó el día 26 (su día de suspensión)
    assert R.periodo_de_pago(26, s) == P.CRITICO    # pagó el día 27
    assert R.periodo_de_pago(39, s) == P.CRITICO
    assert R.periodo_de_pago(40, s) == P.PENDIENTE


def test_optimo_acotado_por_suspension():
    s = R.dias_suspension(0, 1, 1, 31, 5)           # suspensión al día 5
    assert R.periodo_de_pago(5, s) == P.OPTIMO
    assert R.periodo_de_pago(6, s) == P.CRITICO


def test_vencimiento_invalido_usa_diapago():
    for dif in (None, -13, 32):
        assert R.desfase_vencimiento(dif, 3, 1, 31) == 2
    assert R.desfase_vencimiento(None, 31, 1, 28) == 27   # febrero: acota a fin de mes
    assert R.desfase_vencimiento(None, 2, 15, 31) == 0    # cae antes de la emisión
    assert R.desfase_vencimiento(None, None, 1, 31) == 1  # diapago nulo → 2
    assert R.desfase_vencimiento(None, 0, 1, 31) == 1     # diapago 0 → 2
    assert R.desfase_vencimiento(0, 3, 1, 31) == 0 and R.desfase_vencimiento(31, 3, 1, 31) == 31


def test_diapago_efectivo():
    assert R.diapago_efectivo(None) == 2 and R.diapago_efectivo(0) == 2
    assert R.diapago_efectivo(-1) == 2 and R.diapago_efectivo(5) == 5


def test_corte_nulo_es_15():
    assert R.corte_efectivo(None) == 15
    assert R.dias_suspension(1, 2, 1, 31, None) == 16


def test_de_fechas():
    assert R.dias_suspension_de_fechas(date(2026, 2, 1), None, 31, 15) == 27 + 15
    assert R.dias_suspension_de_fechas(date(2026, 12, 1), date(2026, 12, 3), 3, 23) == 25


def test_mora():
    assert R.dias_mora(16, 16) == 0 and R.dias_mora(17, 16) == 1 and R.dias_mora(20, 16) == 4
    assert R.dias_mora(-3, 16) == 0


def test_constantes():
    assert R.DIAS_OPTIMO == 10 and R.DIA_PAGO_DEFECTO == 2
    assert R.VENCIMIENTO_MAX_DIAS == 31 and R.DIAS_CRITICO_TRAS_SUSPENSION == 14


def test_pesos_y_umbrales():
    assert R.PESOS[P.OPTIMO] == 100 and R.PESOS[P.ACEPTABLE] == 75
    assert R.PESOS[P.CRITICO] == 40 and R.PESOS[P.PENDIENTE] == 0 and R.PESOS[P.SIN_PAGO] == 0
    assert R.UMBRALES_RIESGO == ((90, "BAJO"), (70, "MEDIO"), (50, "ALTO"))


def test_score_centesimas_empate_redondea_hacia_arriba():
    from futuisp_analytics.domain.services.reglas_pago import (
        puntos_ponderados,
        score_centesimas,
    )

    # 3 aceptables de 8: 225/8 = 28.125 exacto -> 28.13 (half-up, no al par).
    assert score_centesimas(puntos_ponderados(0, 3, 0, 0), 8) == 2813
    # 1 aceptable de 8: 9.375 -> 9.38.
    assert score_centesimas(puntos_ponderados(0, 1, 0, 0), 8) == 938


def test_score_centesimas_sin_empate():
    from futuisp_analytics.domain.services.reglas_pago import score_centesimas

    assert score_centesimas(100, 3) == 3333
    assert score_centesimas(200, 3) == 6667


def test_calcular_score_empate_half_up():
    from futuisp_analytics.domain.services.score_calculator import ScoreCalculator

    assert ScoreCalculator.calcular_score(8, 0, 3, 0, 5) == 28.13
