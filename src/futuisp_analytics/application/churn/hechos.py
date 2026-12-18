"""Hechos brutos del churn temporal y puerto para obtenerlos."""
from dataclasses import dataclass
from typing import Protocol

import polars as pl


@dataclass(frozen=True)
class HechosChurn:
    """Tablas crudas con fechas normalizadas.

    facturas: idcliente Int64, emitido Date, total Float64, fp Date (null = sin pago),
        vencimiento Date (null si falta o es inválido).
    clientes: id, estado, fr (null si no RETIRADO), fecha_retirado_cruda, diapago,
        corteautomatico, zona (Int64), credito Int8.
    soporte: idcliente Int64, fecha Date.
    """

    facturas: pl.DataFrame
    clientes: pl.DataFrame
    soporte: pl.DataFrame


class FuenteHechosChurn(Protocol):
    """Puerto: origen de los hechos brutos y de los datos de contacto."""

    async def extraer(self) -> HechosChurn:
        """Devuelve los hechos brutos de facturas, clientes y soporte."""
        ...

    async def contactos(self, ids: list[int]) -> pl.DataFrame:
        """Devuelve id, nombre, telefono, correo, direccion para los ids dados."""
        ...
