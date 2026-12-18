"""Tests del caso de uso ObtenerHistorialUsuario con repo falso en memoria."""
from datetime import date
from decimal import Decimal

import pytest

from futuisp_analytics.application.ports.factura_repository import FacturaRepository
from futuisp_analytics.application.use_cases.obtener_historial_usuario import (
    ObtenerHistorialUsuario,
)
from futuisp_analytics.domain.entities.analisis_pago import AnalisisPago
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago
from futuisp_analytics.domain.value_objects.poblacion import Poblacion


def _analisis(factura_id: int, periodo: PeriodoPago) -> AnalisisPago:
    return AnalisisPago(
        factura_id=factura_id,
        cliente_id=1,
        cliente_nombre="Cliente",
        fecha_emision=date(2026, 1, factura_id),
        dia_corte=17,
        fecha_corte_real=date(2026, 1, 17),
        fecha_primer_pago=None,
        estado_factura="Pagado",
        monto_total=Decimal("10"),
        monto_pagado=Decimal("10"),
        periodo_pago=periodo,
        dias_hasta_pago=1,
        zona=1,
        operador_id=None,
    )


class RepoFalso(FacturaRepository):
    def __init__(self, facturas: list[AnalisisPago]):
        self.facturas = facturas
        self.poblacion_recibida = None

    async def obtener_analisis_mes(self, fecha_inicio, fecha_fin, zona_id=None, poblacion=Poblacion.CON_GRACIA):
        return self.facturas

    async def obtener_metricas_agregadas(
        self, fecha_inicio, fecha_fin, zona_id=None, poblacion=Poblacion.CON_GRACIA
    ):
        return {}

    async def obtener_analisis_usuario(
        self, usuario_id, fecha_inicio=None, fecha_fin=None, poblacion=Poblacion.CON_GRACIA
    ):
        self.poblacion_recibida = poblacion
        return self.facturas

    async def obtener_top_usuarios(
        self, fecha_inicio, fecha_fin, limite=100, orden="mejor", poblacion=Poblacion.CON_GRACIA
    ):
        return []


@pytest.mark.asyncio
async def test_en_plazo_no_cuenta_en_score():
    repo = RepoFalso([_analisis(1, PeriodoPago.OPTIMO), _analisis(2, PeriodoPago.EN_PLAZO)])
    res = await ObtenerHistorialUsuario(repo).execute(1)
    assert res["resumen"]["total_facturas"] == 1
    assert res["resumen"]["por_periodo"]["EN_PLAZO"] == 1
    assert res["score"]["total"] == 100
    listadas = [f for fs in res["facturas_por_mes"].values() for f in fs]
    assert {f["periodo_pago"] for f in listadas} == {"OPTIMO", "EN_PLAZO"}


@pytest.mark.asyncio
async def test_pasa_poblacion_al_repo():
    repo = RepoFalso([_analisis(1, PeriodoPago.OPTIMO)])
    await ObtenerHistorialUsuario(repo).execute(1, poblacion=Poblacion.TODOS)
    assert repo.poblacion_recibida is Poblacion.TODOS
    await ObtenerHistorialUsuario(repo).execute(1)
    assert repo.poblacion_recibida is Poblacion.CON_GRACIA


@pytest.mark.asyncio
async def test_sin_facturas_mensaje_con_gracia():
    res = await ObtenerHistorialUsuario(RepoFalso([])).execute(7)
    assert res == {
        "usuario_id": 7,
        "mensaje": "Cliente con promesa de pago activa o sin facturas. Use poblacion=todos para verlo.",
        "score": None,
    }


@pytest.mark.asyncio
async def test_sin_facturas_mensaje_estandar():
    res = await ObtenerHistorialUsuario(RepoFalso([])).execute(7, poblacion=Poblacion.ESTANDAR)
    assert res["mensaje"] == (
        "Cliente no estándar (fecha de pago especial o promesa de pago) o sin facturas. "
        "Use poblacion=todos para verlo."
    )


@pytest.mark.asyncio
async def test_sin_facturas_no_estandar_mensaje_original():
    res = await ObtenerHistorialUsuario(RepoFalso([])).execute(7, poblacion=Poblacion.TODOS)
    assert res["mensaje"] == "No se encontraron facturas para este usuario"


@pytest.mark.asyncio
async def test_sin_pago_aparece_en_por_periodo_y_cuenta_en_total():
    repo = RepoFalso([_analisis(1, PeriodoPago.OPTIMO), _analisis(2, PeriodoPago.SIN_PAGO)])
    res = await ObtenerHistorialUsuario(repo).execute(1)
    assert res["resumen"]["por_periodo"]["SIN_PAGO"] == 1
    assert res["resumen"]["total_facturas"] == 2
