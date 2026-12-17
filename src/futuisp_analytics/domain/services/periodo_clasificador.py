"""Servicio de dominio para clasificación de períodos de pago."""
from datetime import date, datetime

from futuisp_analytics.domain.services.reglas_pago import corte_efectivo, periodo_por_dias
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago


class PeriodoClasificador:
    """
    Servicio de dominio que clasifica el período de pago de una factura.

    Con pago, según los días entre emisión y pago (precedencia exacta):
    - dias <= 10: OPTIMO (incluye pagos adelantados, dias < 0)
    - dias <= corte: ACEPTABLE
    - dias <= 30: CRITICO
    - si no: PENDIENTE
    Un dia_corte None se trata como 15.

    Sin pago: EN_PLAZO si no está pagada y aún no supera el corte; si no,
    PENDIENTE (estado "No pagado") o SIN_PAGO.
    """

    @staticmethod
    def clasificar(
        estado_factura: str,
        fecha_pago: date | datetime | None,
        fecha_emision: date,
        dia_corte: int | None,
        hoy: date | None = None,
    ) -> PeriodoPago:
        """
        Clasifica el período de pago según reglas de negocio.
        
        Args:
            estado_factura: Estado de la factura ("Pagado", "No pagado", etc.)
            fecha_pago: Fecha en que se realizó el pago (puede ser None)
            fecha_emision: Fecha de emisión de la factura
            dia_corte: Día límite de corte para el cliente
            hoy: Fecha de referencia (default: hoy)
            
        Returns:
            PeriodoPago correspondiente según la clasificación
        """
        
        # Sin registro de pago
        if fecha_pago is None:
            hoy = hoy or date.today()
            if (
                (hoy - fecha_emision).days <= corte_efectivo(dia_corte)
                and (estado_factura or "").strip().lower() != "pagado"
            ):
                return PeriodoPago.EN_PLAZO
            if estado_factura == "No pagado":
                return PeriodoPago.PENDIENTE
            return PeriodoPago.SIN_PAGO
        
        # Normalizar fecha_pago a date si es datetime
        if isinstance(fecha_pago, datetime):
            fecha_pago = fecha_pago.date()
        
        # Calcular días transcurridos desde emisión
        dias_transcurridos = (fecha_pago - fecha_emision).days
        
        return periodo_por_dias(dias_transcurridos, dia_corte)
