"""Clasificación por suspensión real en `FacturaRepositoryImpl._analisis_de_fila`."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago
from futuisp_analytics.infrastructure.database.repositories.factura_repository_impl import (
    FacturaRepositoryImpl,
)


def _fila(**kw):
    base = dict(
        id=1, idcliente=7, nombre="Cliente", emitido=date(2026, 12, 1),
        vencimiento=date(2026, 12, 2), diapago=2, corteautomatico=15,
        fecha_primer_pago=None, estado="Pagado", total=Decimal("10"),
        total_pagado=Decimal("10"), zona=1, operador_id=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _analizar(**kw):
    return FacturaRepositoryImpl._analisis_de_fila(_fila(**kw))


def test_estandar_pagado_el_dia_de_suspension_es_aceptable():
    a = _analizar(fecha_primer_pago=datetime(2026, 12, 17, 10, 30))
    assert a.periodo_pago is PeriodoPago.ACEPTABLE
    assert a.fecha_corte_real == date(2026, 12, 17)
    assert a.fecha_primer_pago == date(2026, 12, 17)
    assert a.dias_hasta_pago == 16


def test_estandar_pagado_tras_la_suspension_es_critico():
    a = _analizar(fecha_primer_pago=datetime(2026, 12, 18, 9, 0))
    assert a.periodo_pago is PeriodoPago.CRITICO


def test_vence_dia_3_corte_23_suspende_el_26():
    ok = _analizar(
        vencimiento=date(2026, 12, 3), corteautomatico=23,
        fecha_primer_pago=datetime(2026, 12, 26, 23, 59),
    )
    assert ok.periodo_pago is PeriodoPago.ACEPTABLE
    tarde = _analizar(
        vencimiento=date(2026, 12, 3), corteautomatico=23,
        fecha_primer_pago=datetime(2026, 12, 27, 0, 1),
    )
    assert tarde.periodo_pago is PeriodoPago.CRITICO
    assert tarde.fecha_corte_real == date(2026, 12, 26)


def test_sin_vencimiento_usa_respaldo_por_diapago():
    a = _analizar(
        vencimiento=None, diapago=3, corteautomatico=15,
        fecha_primer_pago=date(2026, 12, 18),
    )
    # desfase = 3 - 1 = 2; suspensión = 2 + 15 = 17 días → 2026-12-18
    assert a.fecha_corte_real == date(2026, 12, 18)
    assert a.periodo_pago is PeriodoPago.ACEPTABLE


def test_pago_en_los_primeros_diez_dias_es_optimo():
    a = _analizar(fecha_primer_pago=datetime(2026, 12, 10, 8, 0))
    assert a.periodo_pago is PeriodoPago.OPTIMO


def test_corteautomatico_nulo_usa_respaldo_15():
    a = _analizar(corteautomatico=None, fecha_primer_pago=datetime(2026, 12, 17, 1, 0))
    assert a.dia_corte == 15
    assert a.fecha_corte_real == date(2026, 12, 17)
    assert a.periodo_pago is PeriodoPago.ACEPTABLE


def test_sin_pago_dentro_de_plazo_es_en_plazo():
    hoy = date.today()
    a = _analizar(emitido=hoy, vencimiento=hoy, estado="No pagado", fecha_primer_pago=None)
    assert a.periodo_pago is PeriodoPago.EN_PLAZO


def test_consulta_base_incluye_vencimiento_y_diapago():
    consulta = FacturaRepositoryImpl._consulta_base()
    columnas = {c.name for c in consulta.selected_columns}
    assert {"vencimiento", "diapago", "corteautomatico", "fecha_primer_pago"} <= columnas


def test_consulta_base_excluye_facturas_sin_emision_valida():
    """Regresión: emitido '0000-00-00' llega como texto y rompía el historial con 500."""
    sql = str(FacturaRepositoryImpl._consulta_base().compile()).lower()
    assert "facturas.emitido >" in sql


def test_vencimiento_cero_como_texto_usa_respaldo():
    """Regresión: el driver entrega '0000-00-00' como str; antes daba TypeError (500)."""
    a = _analizar(vencimiento="0000-00-00", diapago=2, corteautomatico=15)
    assert a.fecha_corte_real == date(2026, 12, 17)
