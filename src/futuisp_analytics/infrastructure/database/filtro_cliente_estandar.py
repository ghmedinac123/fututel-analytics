"""Traducción de la población de clientes a SQL y SQLAlchemy."""
from sqlalchemy import ColumnElement, and_, exists, select

from futuisp_analytics.domain.services.politica_cliente_estandar import (
    PoliticaClienteEstandar,
)
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.infrastructure.database.models import (
    Credito,
    TblAvisoUser,
    Usuario,
)


def filtro_poblacion_sql(
    poblacion: Poblacion, alias_usuario: str = "u", alias_aviso: str = "a"
) -> str | None:
    """Fragmento SQL crudo (MySQL) de la población; `None` si no filtra (TODOS)."""
    if poblacion is Poblacion.TODOS:
        return None
    sin_credito = (
        f"NOT EXISTS (SELECT 1 FROM credito cr WHERE cr.idcliente = {alias_usuario}.id)"
    )
    if poblacion.exige_plantilla_estandar:
        return (
            f"({alias_aviso}.diapago = {PoliticaClienteEstandar.DIA_PAGO} "
            f"AND {alias_aviso}.corteautomatico = {PoliticaClienteEstandar.DIAS_CORTE} "
            f"AND {sin_credito})"
        )
    return f"({sin_credito})"


def condicion_poblacion_orm(poblacion: Poblacion) -> ColumnElement[bool] | None:
    """Condición ORM de la población (requiere join Usuario-TblAvisoUser); `None` si TODOS."""
    if poblacion is Poblacion.TODOS:
        return None
    sin_credito = ~exists(select(Credito.id).where(Credito.idcliente == Usuario.id))
    if poblacion.exige_plantilla_estandar:
        return and_(
            TblAvisoUser.diapago == PoliticaClienteEstandar.DIA_PAGO,
            TblAvisoUser.corteautomatico == PoliticaClienteEstandar.DIAS_CORTE,
            sin_credito,
        )
    return sin_credito

