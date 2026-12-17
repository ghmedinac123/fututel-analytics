# domain/services/score_calculator.py
"""Servicio de dominio para cálculo de scores."""
from futuisp_analytics.domain.services.reglas_pago import (
    PESOS,
    RIESGO_MINIMO,
    UMBRALES_RIESGO,
)
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago


class ScoreCalculator:
    """Calcula scores de comportamiento de pago."""
    
    @staticmethod
    def calcular_score(
        total_facturas: int,
        facturas_optimas: int,
        facturas_aceptables: int,
        facturas_criticas: int,
        facturas_pendientes: int,
    ) -> float:
        """
        Calcula score ponderado (0-100).
        
        Fórmula única:
        Score = (
            OPTIMO × 100 +
            ACEPTABLE × 75 +
            CRITICO × 40 +
            PENDIENTE × 0
        ) / total_facturas
        
        Args:
            total_facturas: Total de facturas del cliente
            facturas_optimas: Pagadas en día 1-10
            facturas_aceptables: Pagadas día 11 hasta corte
            facturas_criticas: Pagadas después de corte hasta día 30
            facturas_pendientes: Sin pagar o después del día 31
            
        Returns:
            Score entre 0.0 y 100.0
        """
        if total_facturas == 0:
            return 0.0
        
        puntos = (
            facturas_optimas * PESOS[PeriodoPago.OPTIMO]
            + facturas_aceptables * PESOS[PeriodoPago.ACEPTABLE]
            + facturas_criticas * PESOS[PeriodoPago.CRITICO]
            + facturas_pendientes * PESOS[PeriodoPago.PENDIENTE]
        )
        
        return round(puntos / total_facturas, 2)
    
    @staticmethod
    def calcular_nivel_riesgo(
        score: float, 
        total_facturas: int,
        umbral_minimo: int = 2  # ✅ NUEVO: Parámetro configurable con default
    ) -> str:
        """
        Determina nivel de riesgo según score.
        
        Args:
            score: Score calculado (0-100)
            total_facturas: Total de facturas históricas
            umbral_minimo: Mínimo de facturas para evaluar (default: 3)
            
        Returns:
            Nivel de riesgo: BAJO, MEDIO, ALTO, CRITICO, SIN_EVALUAR
        """
        # ✅ NUEVO: Validar umbral configurable
        if total_facturas < umbral_minimo:
            return "SIN_EVALUAR"
        
        for minimo, nivel in UMBRALES_RIESGO:
            if score >= minimo:
                return nivel
        return RIESGO_MINIMO
    
    @staticmethod
    def calcular_porcentaje_puntualidad(
        total_facturas: int,
        facturas_optimas: int
    ) -> float:
        """
        Calcula porcentaje de facturas pagadas a tiempo.
        
        Args:
            total_facturas: Total de facturas
            facturas_optimas: Facturas pagadas en día 1-10
            
        Returns:
            Porcentaje de puntualidad (0-100)
        """
        if total_facturas == 0:
            return 0.0
        return round((facturas_optimas / total_facturas) * 100, 2)