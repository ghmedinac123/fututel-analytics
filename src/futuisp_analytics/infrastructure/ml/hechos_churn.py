"""Extracción de hechos brutos de churn desde la réplica MikroWisp (solo lectura)."""
import logging

import polars as pl
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from futuisp_analytics.application.churn.hechos import HechosChurn
from futuisp_analytics.infrastructure.database.dataframe import resultado_a_dataframe

logger = logging.getLogger(__name__)

_SQL_FACTURAS = text("""
    SELECT f.idcliente AS idcliente,
           CAST(f.emitido AS CHAR) AS emitido,
           f.total AS total,
           CAST(op.fecha_pago AS CHAR) AS fp,
           CAST(f.vencimiento AS CHAR) AS vencimiento
    FROM facturas f
    LEFT JOIN (
        SELECT nfactura, MIN(fecha_pago) AS fecha_pago
        FROM operaciones
        WHERE cobrado > 0
        GROUP BY nfactura
    ) op ON op.nfactura = f.id
    WHERE f.estado <> 'Anulado' AND f.total > 0
""")

_SQL_CLIENTES = text("""
    SELECT u.id AS id,
           u.estado AS estado,
           CAST(av.fecha_retirado AS CHAR) AS fecha_retirado,
           av.diapago AS diapago,
           av.corteautomatico AS corteautomatico,
           av.zona AS zona,
           CASE WHEN EXISTS (SELECT 1 FROM credito cr WHERE cr.idcliente = u.id)
                THEN 1 ELSE 0 END AS credito
    FROM usuarios u
    LEFT JOIN tblavisouser av ON av.cliente = u.id
""")

_SQL_SOPORTE = text("""
    SELECT idcliente AS idcliente, CAST(fecha_soporte AS CHAR) AS fecha
    FROM soporte
""")

_SQL_CONTACTOS = text("""
    SELECT id, nombre, telefono, movil, correo, direccion_principal AS direccion
    FROM usuarios
    WHERE id IN :ids
""").bindparams(bindparam("ids", expanding=True))


def fecha_segura(col: str) -> pl.Expr:
    """Texto YYYY-MM-DD[...] a Date; vacío, 0000-00-00 o inválido a null."""
    return (
        pl.col(col).cast(pl.Utf8).str.slice(0, 10)
        .str.strptime(pl.Date, "%Y-%m-%d", strict=False)
        .alias(col)
    )


def _con_esquema(df: pl.DataFrame, esquema: dict[str, pl.DataType]) -> pl.DataFrame:
    """Selecciona las columnas del esquema con su dtype exacto."""
    return df.select([pl.col(c).cast(t) for c, t in esquema.items()])


class ExtractorHechosChurn:
    """Implementa FuenteHechosChurn leyendo de la base con una AsyncSession."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _leer(self, query, params: dict | None = None) -> pl.DataFrame:
        resultado = await self._session.execute(query, params or {})
        return resultado_a_dataframe(resultado)

    async def extraer(self) -> HechosChurn:
        """Lee facturas, clientes y soporte con fechas normalizadas."""
        facturas = (await self._leer(_SQL_FACTURAS)).with_columns(
            fecha_segura("emitido"), fecha_segura("fp"), fecha_segura("vencimiento")
        )
        clientes = (await self._leer(_SQL_CLIENTES)).with_columns(
            fecha_segura("fecha_retirado").alias("fecha_retirado_cruda")
        ).with_columns(
            pl.col("zona").cast(pl.Int64, strict=False)
        ).with_columns(
            pl.when(pl.col("estado").cast(pl.Utf8) == "RETIRADO")
            .then(pl.col("fecha_retirado_cruda"))
            .otherwise(None)
            .alias("fr")
        )
        soporte = (await self._leer(_SQL_SOPORTE)).with_columns(fecha_segura("fecha"))
        hechos = HechosChurn(
            facturas=_con_esquema(facturas, {
                "idcliente": pl.Int64, "emitido": pl.Date,
                "total": pl.Float64, "fp": pl.Date,
                "vencimiento": pl.Date,
            }),
            clientes=_con_esquema(clientes, {
                "id": pl.Int64, "estado": pl.Utf8, "fr": pl.Date,
                "fecha_retirado_cruda": pl.Date, "diapago": pl.Int64,
                "corteautomatico": pl.Int64, "zona": pl.Int64, "credito": pl.Int8,
            }),
            soporte=_con_esquema(soporte, {"idcliente": pl.Int64, "fecha": pl.Date}),
        )
        logger.info(
            "Hechos churn: %d facturas, %d clientes, %d soportes",
            hechos.facturas.height, hechos.clientes.height, hechos.soporte.height,
        )
        return hechos

    async def contactos(self, ids: list[int]) -> pl.DataFrame:
        """Contacto de los ids dados; el móvil prima sobre el teléfono."""
        columnas = ["id", "nombre", "telefono", "correo", "direccion"]
        if not ids:
            return pl.DataFrame(schema={c: pl.Utf8 for c in columnas} | {"id": pl.Int64})
        df = await self._leer(_SQL_CONTACTOS, {"ids": ids})
        df = df.with_columns(
            pl.col(c).cast(pl.Utf8).str.strip_chars() for c in ("telefono", "movil", "correo", "direccion")
        )
        return df.select(
            pl.col("id").cast(pl.Int64),
            pl.col("nombre").cast(pl.Utf8).str.strip_chars()
            .pipe(lambda c: pl.when(c != "").then(c)).fill_null("Sin nombre"),
            pl.coalesce(
                pl.when(pl.col("movil") != "").then(pl.col("movil")),
                pl.when(pl.col("telefono") != "").then(pl.col("telefono")),
            ).fill_null("Sin teléfono").alias("telefono"),
            pl.when(pl.col("correo") != "").then(pl.col("correo")).fill_null("Sin correo").alias("correo"),
            pl.when(pl.col("direccion") != "").then(pl.col("direccion")).fill_null("Sin dirección").alias("direccion"),
        )
