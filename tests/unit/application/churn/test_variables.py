"""Tests de las variables point-in-time del churn."""
from datetime import date, timedelta

import polars as pl
import pytest

from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.application.churn.variables import VARIABLES, construir_variables

T = date(2026, 6, 1)


def d(dias_antes: int) -> date:
    return T - timedelta(days=dias_antes)


def hechos(facturas, tickets=(), corte=15, zona=3, diapago=1) -> HechosChurn:
    """facturas: (idcliente, emitido, total, fp[, vencimiento]); sin vencimiento = nulo."""
    f = pl.DataFrame(
        [tuple(r) + (None,) * (5 - len(r)) for r in facturas],
        schema={
            "idcliente": pl.Int64, "emitido": pl.Date, "total": pl.Float64,
            "fp": pl.Date, "vencimiento": pl.Date,
        },
        orient="row",
    )
    clientes = pl.DataFrame(
        {
            "id": [1], "estado": ["ACTIVO"], "fr": [None], "fecha_retirado_cruda": [None],
            "diapago": [diapago], "corteautomatico": [corte], "zona": [zona], "credito": [0],
        },
        schema={
            "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date, "fecha_retirado_cruda": pl.Date,
            "diapago": pl.Int64, "corteautomatico": pl.Int64, "zona": pl.Int64,
            "credito": pl.Int8,
        },
    )
    s = pl.DataFrame(
        [(1, t) for t in tickets], schema={"idcliente": pl.Int64, "fecha": pl.Date}, orient="row"
    )
    return HechosChurn(facturas=f, clientes=clientes, soporte=s)


def fila(h: HechosChurn) -> dict:
    return construir_variables(h, T).row(0, named=True)


def test_sin_fuga():
    vieja = (1, d(100), 50.0, None)
    frontera = (1, d(30), 40.0, None)
    base = [vieja, frontera, (1, d(40), 60.0, d(35)), (1, d(10), 70.0, None)]
    h = hechos(base, tickets=[d(5), d(60)])
    futuro = [
        (1, d(100), 50.0, d(-5)),  # pago posterior a T de factura vieja
        (1, d(30), 40.0, T),  # pago exactamente en T: sigue impaga
        (1, d(40), 60.0, d(35)),
        (1, d(10), 70.0, None),
        (1, d(-3), 999.0, None),  # emitida despues de T
        (1, T, 10.0, T),  # emitida en T
    ]
    h2 = hechos(futuro, tickets=[d(5), d(60), d(-1), T])
    assert construir_variables(h, T).equals(construir_variables(h2, T))


def test_ultimo_monto_determinista_con_empates():
    a = [(1, d(10), 10.0, None), (1, d(10), 30.0, None), (1, d(20), 20.0, None)]
    r1 = fila(hechos(a))["ratio_ultimo_monto"]
    r2 = fila(hechos(a[::-1]))["ratio_ultimo_monto"]
    assert r1 == r2 == pytest.approx(30.0 / 20.0)


def test_fronteras_de_ventanas():
    r = fila(hechos([
        (1, d(90), 10.0, d(89)),  # dias 1, dentro de 3m
        (1, d(91), 10.0, d(90)),  # solo 6m
        (1, d(180), 10.0, d(179)),  # dentro de 6m
        (1, d(181), 10.0, d(180)),  # fuera
    ]))
    assert r["pagos_puntuales_3m"] == 1
    assert r["pagos_puntuales_6m"] == 3


def test_multicliente_y_clientes_ausentes():
    h = hechos([(1, d(10), 10.0, None), (2, d(5), 10.0, None), (3, d(-1), 10.0, None),
                (9, d(5), 10.0, None)])
    extra = h.clientes.vstack(h.clientes.with_columns(pl.lit(2, pl.Int64).alias("id"))).vstack(
        h.clientes.with_columns(pl.lit(3, pl.Int64).alias("id")))
    df = construir_variables(HechosChurn(h.facturas, extra, h.soporte), T)
    assert df["usuario_id"].to_list() == [1, 2]


def test_vencida_respeta_corte():
    assert fila(hechos([(1, d(15), 10.0, None)]))["facturas_vencidas"] == 0
    r = fila(hechos([(1, d(16), 10.0, None)]))
    assert r["facturas_vencidas"] == 1 and r["deuda_vencida"] == 10.0


def test_corte_nulo_usa_defecto():
    assert fila(hechos([(1, d(16), 10.0, None)], corte=None))["facturas_vencidas"] == 1


def test_ventanas():
    r = fila(hechos([
        (1, d(10), 100.0, d(5)),    # dias 5, puntual, 3m
        (1, d(50), 200.0, d(30)),   # dias 20, tardío, 3m
        (1, d(120), 300.0, d(100)), # dias 20, tardío, 3a6m
        (1, d(200), 900.0, d(199)), # fuera de 6m
    ]))
    assert r["pagos_puntuales_3m"] == 1 and r["pagos_puntuales_6m"] == 1
    assert r["pagos_tardios_3m"] == 1 and r["pagos_tardios_6m"] == 2
    assert r["promedio_dias_pago_6m"] == pytest.approx(15.0)
    assert r["tendencia_dias_pago"] == pytest.approx(12.5 - 20.0)
    assert r["monto_promedio_6m"] == pytest.approx(200.0)
    assert r["ratio_ultimo_monto"] == pytest.approx(0.5)
    assert r["pct_puntual_6m"] == pytest.approx(100 / 3)
    assert r["total_facturas"] == 4
    assert r["ultima_emision"] == d(10)
    assert r["dias_sin_pago"] == 5
    assert r["antiguedad_meses"] == pytest.approx(200 / 30)
    assert r["mes"] == 6.0 and r["zona"] == 3.0


def test_nunca_pago():
    r = fila(hechos([(1, d(40), 10.0, None), (1, d(10), 10.0, None)]))
    assert r["dias_sin_pago"] == 40
    assert r["promedio_dias_pago_6m"] is None and r["tendencia_dias_pago"] is None


def test_tickets_ventanas():
    r = fila(hechos([(1, d(10), 10.0, None)], tickets=[d(1), d(30), d(31), d(90), d(91)]))
    assert r["tickets_30d"] == 2 and r["tickets_90d"] == 4


def test_columnas_y_tipos():
    assert VARIABLES[0] == "facturas_vencidas" and len(VARIABLES) == 16
    df = construir_variables(hechos([(1, d(10), 10.0, None)]), T)
    assert df.columns == [
        "usuario_id", *VARIABLES, "ultima_emision", "deuda_vencida", "total_facturas",
        "pct_puntual_6m",
    ]
    for c in VARIABLES:
        assert df.schema[c] == pl.Float64, c
    assert df.schema["usuario_id"] == pl.Int64 and df.schema["total_facturas"] == pl.Int64
    assert df.schema["ultima_emision"] == pl.Date


def _vencidas(emitido, venc, diapago, corte, t, fp=None):
    h = hechos([(1, emitido, 10.0, fp, venc)], corte=corte, diapago=diapago)
    return construir_variables(h, t).row(0, named=True)


def test_vencida_estandar_por_vencimiento_real():
    emitido, venc = date(2026, 12, 1), date(2026, 12, 2)  # s = 1 + 15 = 16
    assert _vencidas(emitido, venc, 2, 15, date(2026, 12, 17))["facturas_vencidas"] == 0
    assert _vencidas(emitido, venc, 2, 15, date(2026, 12, 18))["facturas_vencidas"] == 1


def test_vencida_con_plantilla_distinta():
    emitido, venc = date(2026, 12, 1), date(2026, 12, 3)  # s = 2 + 23 = 25
    assert _vencidas(emitido, venc, 3, 23, date(2026, 12, 26))["facturas_vencidas"] == 0
    assert _vencidas(emitido, venc, 3, 23, date(2026, 12, 27))["facturas_vencidas"] == 1


def test_pago_tardio_respecto_a_suspension():
    emitido, venc = date(2026, 12, 1), date(2026, 12, 3)  # s = 25
    t = date(2027, 1, 20)
    a_tiempo = _vencidas(emitido, venc, 3, 23, t, fp=date(2026, 12, 26))  # d = 25
    tarde = _vencidas(emitido, venc, 3, 23, t, fp=date(2026, 12, 27))  # d = 26
    assert a_tiempo["pagos_tardios_3m"] == 0 and tarde["pagos_tardios_3m"] == 1


def test_puntual_exige_menos_de_diez_dias():
    emitido, venc = date(2026, 12, 1), date(2026, 12, 2)
    t = date(2027, 1, 20)
    assert _vencidas(emitido, venc, 2, 15, t, fp=date(2026, 12, 10))["pagos_puntuales_3m"] == 1  # d=9
    assert _vencidas(emitido, venc, 2, 15, t, fp=date(2026, 12, 11))["pagos_puntuales_3m"] == 0  # d=10


def test_puntual_no_si_pago_pasa_la_suspension():
    # Vencimiento = emisión y corte 3: s = 3, un pago en d=5 es tardío y no puntual.
    r = _vencidas(date(2026, 12, 1), date(2026, 12, 1), 2, 3, date(2027, 1, 20), fp=date(2026, 12, 6))
    assert r["pagos_puntuales_3m"] == 0 and r["pagos_tardios_3m"] == 1


def test_vencimiento_invalido_usa_respaldo_por_diapago():
    # Sin vencimiento y diapago=2: desfase 1 -> s = 16 igual que el estándar.
    emitido = date(2026, 12, 1)
    assert _vencidas(emitido, None, 2, 15, date(2026, 12, 17))["facturas_vencidas"] == 0
    assert _vencidas(emitido, None, 2, 15, date(2026, 12, 18))["facturas_vencidas"] == 1
