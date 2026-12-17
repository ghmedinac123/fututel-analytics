# domain/value_objects/score_cliente.py
"""Value Object para score de cliente."""
from dataclasses import dataclass



def _calculadora():
    # Import diferido: evita el ciclo value_objects -> score_calculator -> reglas_pago -> value_objects.
    from futuisp_analytics.domain.services.score_calculator import ScoreCalculator

    return ScoreCalculator


@dataclass(frozen=True)
class ScoreCliente:
    """Score de rendimiento del cliente."""
    
    total_facturas: int
    facturas_optimas: int
    facturas_aceptables: int
    facturas_criticas: int
    facturas_pendientes: int
    umbral_minimo: int = 3  # ✅ NUEVO: Configurable con default
    
    @property
    def score_total(self) -> float:
        """
        ✅ USA DOMAIN SERVICE para consistencia.
        """
        return _calculadora().calcular_score(
            total_facturas=self.total_facturas,
            facturas_optimas=self.facturas_optimas,
            facturas_aceptables=self.facturas_aceptables,
            facturas_criticas=self.facturas_criticas,
            facturas_pendientes=self.facturas_pendientes,
        )
    
    @property
    def nivel_riesgo(self) -> str:
        """✅ MODIFICADO: Usar umbral configurable."""
        return _calculadora().calcular_nivel_riesgo(
            self.score_total, 
            self.total_facturas,
            self.umbral_minimo  # ✅ NUEVO PARÁMETRO
        )
    
    @property
    def porcentaje_puntualidad(self) -> float:
        """✅ USA DOMAIN SERVICE."""
        return _calculadora().calcular_porcentaje_puntualidad(
            total_facturas=self.total_facturas,
            facturas_optimas=self.facturas_optimas,
        )