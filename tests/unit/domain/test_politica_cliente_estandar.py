"""Tests de la política de cliente estándar."""
from futuisp_analytics.domain.services.politica_cliente_estandar import (
    PoliticaClienteEstandar,
)


def test_constantes():
    assert PoliticaClienteEstandar.DIA_PAGO == 2
    assert PoliticaClienteEstandar.DIAS_CORTE == 15


def test_default_es_estandar():
    assert PoliticaClienteEstandar.es_estandar(2, 15, False) is True


def test_con_credito_no_es_estandar():
    assert PoliticaClienteEstandar.es_estandar(2, 15, True) is False


def test_diapago_especial_no_es_estandar():
    assert PoliticaClienteEstandar.es_estandar(3, 15, False) is False


def test_corte_especial_no_es_estandar():
    assert PoliticaClienteEstandar.es_estandar(2, 23, False) is False
