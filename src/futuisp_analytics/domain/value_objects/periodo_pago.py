"""Value Object para períodos de pago."""
from enum import Enum


class PeriodoPago(str, Enum):
    """Clasificación de períodos de pago."""
    
    OPTIMO = "OPTIMO"  # Pago días 1-10
    ACEPTABLE = "ACEPTABLE"  # Pago día 11 hasta su día de suspensión
    CRITICO = "CRITICO"  # Pago tras la suspensión (hasta 14 días)
    PENDIENTE = "PENDIENTE"  # Sin pago aún
    SIN_PAGO = "SIN_PAGO"  # Sin registro de pago
    EN_PLAZO = "EN_PLAZO"  # Factura sin pagar dentro del plazo
    
    @property
    def descripcion(self) -> str:
        """Descripción del período."""
        descripciones = {
            self.OPTIMO: "Pago puntual (días 1-10)",
            self.ACEPTABLE: "Pago antes de su suspensión",
            self.CRITICO: "Pago tras la suspensión (hasta 14 días)",
            self.PENDIENTE: "Factura no pagada",
            self.SIN_PAGO: "Sin registro de pago",
            self.EN_PLAZO: "Factura sin pagar dentro del plazo",
        }
        return descripciones[self]
    
    @property
    def porcentaje_rendimiento(self) -> int:
        """Porcentaje de rendimiento asociado."""
        porcentajes = {
            self.OPTIMO: 100,
            self.ACEPTABLE: 75,
            self.CRITICO: 40,
            self.PENDIENTE: 0,
            self.SIN_PAGO: 0,
            self.EN_PLAZO: 0,
        }
        return porcentajes[self]