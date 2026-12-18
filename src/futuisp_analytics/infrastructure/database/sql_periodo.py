"""SQL del periodo de pago de una factura, generado desde las reglas de dominio.

Solo usa CASE, COALESCE y aritmética (MIN/MAX de dos argumentos vía CASE), para
que corra igual en MariaDB y sqlite (paridad probada en los tests).
"""
from futuisp_analytics.domain.services.reglas_pago import (
    DIA_CORTE_DEFECTO,
    DIA_PAGO_DEFECTO,
    DIAS_CRITICO_TRAS_SUSPENSION,
    DIAS_OPTIMO,
    VENCIMIENTO_MAX_DIAS,
)

# Expresiones MariaDB sobre la factura `f` (las pruebas usan columnas sqlite).
SQL_DIF_VENC = "DATEDIFF(f.vencimiento, f.emitido)"
SQL_DIA_EMISION = "DAY(f.emitido)"
SQL_DIAS_MES = "DAY(LAST_DAY(f.emitido))"


def sql_corte(corte_expr: str) -> str:
    """Día de corte efectivo: el de la expresión o el del cliente estándar."""
    return f"COALESCE({corte_expr}, {int(DIA_CORTE_DEFECTO)})"


def sql_dias_suspension(
    dif_venc: str, diapago: str, dia_emision: str, dias_mes: str, corte: str
) -> str:
    """Expresión entera equivalente a `reglas_pago.dias_suspension`."""
    dia_pago = (
        f"(CASE WHEN {diapago} IS NULL OR {diapago} <= 0 "
        f"THEN {int(DIA_PAGO_DEFECTO)} ELSE {diapago} END)"
    )
    tope_mes = f"(CASE WHEN {dia_pago} < {dias_mes} THEN {dia_pago} ELSE {dias_mes} END)"
    respaldo = (
        f"(CASE WHEN {tope_mes} - {dia_emision} > 0 "
        f"THEN {tope_mes} - {dia_emision} ELSE 0 END)"
    )
    desfase = (
        f"(CASE WHEN {dif_venc} >= 0 AND {dif_venc} <= {int(VENCIMIENTO_MAX_DIAS)} "
        f"THEN {dif_venc} ELSE {respaldo} END)"
    )
    return f"({desfase} + {sql_corte(corte)})"


def sql_periodo(dias_pago: str, dias_susp: str, pagado: str) -> str:
    """CASE que clasifica una factura como OPTIMO, ACEPTABLE, CRITICO o PENDIENTE."""
    return (
        f"CASE WHEN NOT ({pagado}) THEN 'PENDIENTE' "
        f"WHEN {dias_pago} <= {dias_susp} AND {dias_pago} < {int(DIAS_OPTIMO)} THEN 'OPTIMO' "
        f"WHEN {dias_pago} <= {dias_susp} THEN 'ACEPTABLE' "
        f"WHEN {dias_pago} <= {dias_susp} + {int(DIAS_CRITICO_TRAS_SUSPENSION)} THEN 'CRITICO' "
        f"ELSE 'PENDIENTE' END"
    )


def sql_dias_mora(dias_pago: str, dias_susp: str, pagado: str) -> str:
    """Días de pago posteriores a la suspensión; 0 sin pago o si pagó a tiempo."""
    return (
        f"(CASE WHEN ({pagado}) AND {dias_pago} > {dias_susp} "
        f"THEN {dias_pago} - {dias_susp} ELSE 0 END)"
    )
