"""Traducción de la política de cliente estándar a SQL y SQLAlchemy."""
from sqlalchemy import ColumnElement, and_, exists, select

from futuisp_analytics.domain.services.politica_cliente_estandar import (
    PoliticaClienteEstandar,
)
from futuisp_analytics.infrastructure.database.models import (
    Credito,
    TblAvisoUser,
    Usuario,
)


def filtro_estandar_sql(alias_usuario: str = "u", alias_aviso: str = "a") -> str:
    """Fragmento SQL crudo (MySQL) con la condición de cliente estándar."""
    return (
        f"({alias_aviso}.diapago = {PoliticaClienteEstandar.DIA_PAGO} "
        f"AND {alias_aviso}.corteautomatico = {PoliticaClienteEstandar.DIAS_CORTE} "
        f"AND NOT EXISTS (SELECT 1 FROM credito cr "
        f"WHERE cr.idcliente = {alias_usuario}.id))"
    )


def condicion_estandar_orm() -> ColumnElement[bool]:
    """Condición ORM de cliente estándar (requiere join Usuario-TblAvisoUser)."""
    sin_credito = ~exists(select(Credito.id).where(Credito.idcliente == Usuario.id))
    return and_(
        TblAvisoUser.diapago == PoliticaClienteEstandar.DIA_PAGO,
        TblAvisoUser.corteautomatico == PoliticaClienteEstandar.DIAS_CORTE,
        sin_credito,
    )
