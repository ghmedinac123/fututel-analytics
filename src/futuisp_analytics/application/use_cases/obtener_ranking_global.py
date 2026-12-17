# application/use_cases/obtener_ranking_global.py
"""Caso de uso: Obtener ranking global de usuarios con paginación."""
from datetime import date
from typing import Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
import polars as pl
from futuisp_analytics.application.ports.ranking_repository import RankingRepository
from futuisp_analytics.application.services.scoring_polars import agregar_score
from futuisp_analytics.infrastructure.config.settings import get_settings
from futuisp_analytics.infrastructure.database.repositories.ranking_repository_impl import (
    RankingRepositoryImpl,
)

_COLUMNAS_SALIDA = [
    "usuario_id", "nombre", "cedula", "telefono", "correo", "direccion", "estado",
    "score", "nivel_riesgo", "total_facturas", "facturas_puntuales",
    "facturas_morosas", "dias_mora_promedio",
]

class ObtenerRankingGlobal:
    """Obtiene ranking global de usuarios con filtros y paginación."""
    
    def __init__(self, session: AsyncSession, repo: RankingRepository | None = None):
        self.session = session
        self.settings = get_settings()
        self.repo = repo or RankingRepositoryImpl(session)
    
    # ✅ CORRECCIÓN: Estos métodos van al nivel de la CLASE, no dentro de __init__
    async def execute(
        self,
        pagina: int = 1,
        por_pagina: int = 50,
        orden: str = "peor",
        buscar: str | None = None,
        nivel_riesgo: str | None = None,
        fecha_inicio: date | None = None,
        fecha_fin: date | None = None,
        sin_limite: bool = False,  # ✅ NUEVO PARÁMETRO
        solo_estandar: bool = True,
    ) -> Dict[str, Any]:
        """Ejecuta el caso de uso."""
        
        # Validaciones
        pagina = max(1, pagina)
    
        # ✅ SI sin_limite=True, no aplicar el límite de 100
        if sin_limite:
            # Para estadísticas globales, sin restricción
            pass  
        else:
            # Para paginación normal, límite de 100
            por_pagina = min(100, max(1, por_pagina))
        
        # ✅ Obtener contadores de facturas por categoría
        df_usuarios = await self.repo.obtener_contadores(
            buscar, solo_estandar, self.settings.score_umbral_minimo_facturas
        )
        
        filtros = {
            "buscar": buscar,
            "nivel_riesgo": nivel_riesgo,
            "fecha_inicio": str(fecha_inicio) if fecha_inicio else None,
            "fecha_fin": str(fecha_fin) if fecha_fin else None,
            "solo_estandar": solo_estandar,
        }

        if df_usuarios.height == 0:
            return {
                "pagina": pagina,
                "por_pagina": por_pagina,
                "total_usuarios": 0,
                "total_paginas": 0,
                "orden": orden,
                "filtros": filtros,
                "usuarios": [],
            }
        
        # ✅ CALCULAR SCORES CON DOMAIN SERVICE
        df_usuarios = agregar_score(
            df_usuarios, self.settings.score_umbral_minimo_facturas
        ).select(_COLUMNAS_SALIDA)
        
        # Filtrar por nivel de riesgo
        if nivel_riesgo:
            df_usuarios = df_usuarios.filter(
                pl.col("nivel_riesgo") == nivel_riesgo.upper()
            )
        
        # Ordenar
        df_usuarios = df_usuarios.sort(
            "score",
            descending=(orden == "mejor")
        )
        
        # Paginar
        total = df_usuarios.height
        inicio = (pagina - 1) * por_pagina
        df_pagina = df_usuarios.slice(inicio, por_pagina)
        
        # Convertir a lista de dicts
        usuarios_list = df_pagina.to_dicts()
        
        return {
            "pagina": pagina,
            "por_pagina": por_pagina,
            "total_usuarios": total,
            "total_paginas": (total + por_pagina - 1) // por_pagina,
            "orden": orden,
            "filtros": filtros,
            "usuarios": usuarios_list,
        }
