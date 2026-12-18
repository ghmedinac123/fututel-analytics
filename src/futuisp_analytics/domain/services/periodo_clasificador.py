"""Servicio de dominio para clasificación de períodos de pago."""
from datetime import date, datetime

from futuisp_analytics.domain.services.reglas_pago import periodo_de_pago
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago


class PeriodoClasificador:
    """
    Servicio de dominio que clasifica el período de pago de una factura.

    Con d = días entre emisión y pago y s = días de suspensión del cliente:
    - d < 10 y d <= s: OPTIMO (incluye pagos adelantados)
    - d <= s: ACEPTABLE (día 11 hasta el día de suspensión incluido)
    - d <= s + 14: CRITICO
    - si no: PENDIENTE

    Sin pago: EN_PLAZO si no está pagada y aún no supera su día de suspensión;
    si no, PENDIENTE (estado "No pagado") o SIN_PAGO.
    """

    @staticmethod
    def clasificar(
        estado_factura: str,
        fecha_pago: date | datetime | None,
        fecha_emision: date,
        dias_susp: int,
        hoy: date | None = None,
    ) -> PeriodoPago:
        """
        Clasifica el período de pago según reglas de negocio.
        
        Args:
            estado_factura: Estado de la factura ("Pagado", "No pagado", etc.)
            fecha_pago: Fecha en que se realizó el pago (puede ser None)
            fecha_emision: Fecha de emisión de la factura
            dias_susp: Días desde la emisión hasta la suspensión del cliente
            hoy: Fecha de referencia (default: hoy)
            
        Returns:
            PeriodoPago correspondiente según la clasificación
        """
        
        # Sin registro de pago
        if fecha_pago is None:
            hoy = hoy or date.today()
            if (
                (hoy - fecha_emision).days <= dias_susp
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
        
        return periodo_de_pago(dias_transcurridos, dias_susp)
