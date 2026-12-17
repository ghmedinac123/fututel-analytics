"""SQL del periodo de pago de una factura, generado desde las reglas de dominio."""
from futuisp_analytics.domain.services.reglas_pago import (
    DIA_CORTE_DEFECTO,
    DIA_LIMITE_CRITICO,
    DIA_OPTIMO_MAX,
)


def sql_corte(corte_expr: str) -> str:
    """Día de corte efectivo: el de la expresión o el del cliente estándar."""
    return f"COALESCE({corte_expr}, {int(DIA_CORTE_DEFECTO)})"


def sql_periodo(dias_expr: str, corte_expr: str, pagado_expr: str) -> str:
    """CASE que clasifica una factura como OPTIMO, ACEPTABLE, CRITICO o PENDIENTE."""
    return (
        f"CASE WHEN NOT ({pagado_expr}) THEN 'PENDIENTE' "
        f"WHEN {dias_expr} <= {int(DIA_OPTIMO_MAX)} THEN 'OPTIMO' "
        f"WHEN {dias_expr} <= {sql_corte(corte_expr)} THEN 'ACEPTABLE' "
        f"WHEN {dias_expr} <= {int(DIA_LIMITE_CRITICO)} THEN 'CRITICO' "
        f"ELSE 'PENDIENTE' END"
    )
