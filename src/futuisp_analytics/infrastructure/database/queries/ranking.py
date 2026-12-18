"""SQL del ranking global: una fila por factura, agregada por usuario."""
from futuisp_analytics.infrastructure.database.filtro_cliente_estandar import (
    filtro_estandar_sql,
)
from futuisp_analytics.infrastructure.database.sql_periodo import sql_corte, sql_periodo

_PAGADO = "op.fecha_pago IS NOT NULL"
_DIAS = "DATEDIFF(op.fecha_pago, f.emitido)"
_CORTE = "av.corteautomatico"


def _escapar_like(texto: str) -> str:
    """Escapa los comodines LIKE (\\, %, _); en MariaDB `\\` es el escape por defecto."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def construir_query_ranking(buscar: str | None, solo_estandar: bool) -> tuple[str, dict]:
    """Construye el SQL del ranking y sus parámetros (sin :umbral, lo añade el llamador)."""
    filtros_sql = [
        "u.estado = 'ACTIVO'",
        "f.total > 0",
        "f.estado != 'Anulado'",
        # Excluye facturas sin pago aún dentro del plazo (NULL-safe por LEFT JOIN av)
        "NOT (op.fecha_pago IS NULL AND LOWER(TRIM(f.estado)) <> 'pagado' "
        f"AND DATEDIFF(CURDATE(), f.emitido) <= {sql_corte(_CORTE)})",
    ]
    params: dict = {}

    if solo_estandar:
        filtros_sql.append(filtro_estandar_sql("u", "av"))

    if buscar:
        filtros_sql.append("(u.nombre LIKE :buscar OR u.cedula LIKE :buscar)")
        params["buscar"] = f"%{_escapar_like(buscar)}%"

    where_clause = " AND ".join(filtros_sql)
    # Puente temporal: la Task 3 usa la suspensión real
    periodo = sql_periodo(_DIAS, f"({sql_corte(_CORTE)} + 1)", _PAGADO)

    query = f"""
        SELECT
            t.usuario_id,
            t.nombre,
            t.cedula,
            t.telefono,
            t.movil,
            t.correo,
            t.direccion,
            t.estado,
            COUNT(t.factura_id) AS total_facturas,
            SUM(t.periodo = 'OPTIMO') AS facturas_optimas,
            SUM(t.periodo = 'ACEPTABLE') AS facturas_aceptables,
            SUM(t.periodo = 'CRITICO') AS facturas_criticas,
            SUM(t.periodo = 'PENDIENTE') AS facturas_pendientes,
            AVG(CASE WHEN t.pagado AND t.dias > t.corte THEN t.dias - t.corte ELSE 0 END)
                AS dias_mora_promedio
        FROM (
            SELECT
                u.id AS usuario_id,
                u.nombre,
                u.cedula,
                u.telefono,
                u.movil,
                u.correo,
                u.direccion_principal AS direccion,
                u.estado,
                f.id AS factura_id,
                {sql_corte(_CORTE)} AS corte,
                CASE WHEN {_PAGADO} THEN 1 ELSE 0 END AS pagado,
                {_DIAS} AS dias,
                {periodo} AS periodo
            FROM usuarios u
            LEFT JOIN facturas f ON f.idcliente = u.id
            LEFT JOIN tblavisouser av ON av.cliente = u.id
            LEFT JOIN (
                SELECT nfactura, MIN(fecha_pago) as fecha_pago
                FROM operaciones
                WHERE cobrado > 0
                GROUP BY nfactura
            ) op ON op.nfactura = f.id
            WHERE {where_clause}
        ) t
        GROUP BY t.usuario_id
        HAVING total_facturas >= :umbral
    """
    return query, params
