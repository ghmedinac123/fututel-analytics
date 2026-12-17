"""Política de dominio: qué es un cliente con condiciones estándar de pago."""


class PoliticaClienteEstandar:
    """
    Define el cliente estándar de facturación.

    Un cliente es estándar si usa la plantilla por defecto (día de pago 2,
    corte automático a los 15 días de gracia, es decir se corta el día 17)
    y no tiene crédito (promesas de pago) registrado.
    """

    DIA_PAGO: int = 2
    DIAS_CORTE: int = 15

    @staticmethod
    def es_estandar(dia_pago: int, corte_automatico: int, tiene_credito: bool) -> bool:
        """Indica si el cliente cumple las condiciones estándar."""
        return (
            dia_pago == PoliticaClienteEstandar.DIA_PAGO
            and corte_automatico == PoliticaClienteEstandar.DIAS_CORTE
            and not tiene_credito
        )
