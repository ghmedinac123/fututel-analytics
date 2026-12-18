"""Endpoints de analytics."""
from datetime import date

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from futuisp_analytics.application.use_cases.obtener_analisis_anual import ObtenerAnalisisAnual
from futuisp_analytics.application.use_cases.obtener_historial_usuario import ObtenerHistorialUsuario
from futuisp_analytics.application.use_cases.obtener_metricas_mes import ObtenerMetricasMes
from futuisp_analytics.application.use_cases.obtener_ranking_global import ObtenerRankingGlobal
from futuisp_analytics.domain.value_objects.poblacion import Poblacion
from futuisp_analytics.application.ports.cache import CachePort
from futuisp_analytics.application.services.cache_en_memoria import CacheConMemo
from futuisp_analytics.infrastructure.cache.redis_cache import redis_cache
from futuisp_analytics.infrastructure.config.settings import get_settings
from futuisp_analytics.infrastructure.database.connection import get_db_session
from futuisp_analytics.infrastructure.database.repositories.factura_repository_impl import (
    FacturaRepositoryImpl,
)
from futuisp_analytics.infrastructure.database.repositories.ranking_repository_impl import (
    RankingRepositoryImpl,
)
from futuisp_analytics.interfaces.api.v1.cache_helper import cacheado
from futuisp_analytics.interfaces.api.v1.schemas import MetricasMesResponse

router = APIRouter(prefix="/analytics", tags=["Analytics"])

SOLO_ESTANDAR_DESC = (
    "Solo clientes con plantilla por defecto (corte día 17) y sin promesa de pago"
)


def _poblacion_de(solo_estandar: bool) -> Poblacion:
    """Puente temporal hasta que la Task 5 añada el parámetro `poblacion`."""
    return Poblacion.ESTANDAR if solo_estandar else Poblacion.TODOS


def cache_key(prefijo: str, *partes, solo_estandar: bool) -> str:
    """Construye la clave de caché incluyendo el flag solo_estandar."""
    base = ":".join([prefijo, *(str(p) for p in partes)])
    return f"{base}:{'std1' if solo_estandar else 'std0'}"


@router.get("/payment-behavior", response_model=MetricasMesResponse)
async def obtener_comportamiento_pagos(
    fecha_inicio: date = Query(
        ...,
        description="Fecha inicio (YYYY-MM-DD)",
        examples=["2024-10-01"]
    ),
    fecha_fin: date = Query(
        ...,
        description="Fecha fin (YYYY-MM-DD)",
        examples=["2024-11-01"]
    ),
    zona_id: int | None = Query(
        None,
        description="ID de zona (opcional)"
    ),
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Obtiene análisis de comportamiento de pagos.
    
    Clasifica los pagos en períodos:
    - OPTIMO: Pagos entre día 1-10
    - ACEPTABLE: Pagos entre día 11 y día de corte
    - CRITICO: Pagos después del día de corte
    - PENDIENTE: Facturas sin pagar
    """
    
    key = cache_key(
        "metricas", fecha_inicio, fecha_fin, zona_id or "all",
        solo_estandar=solo_estandar,
    )

    async def calcular():
        return await ObtenerMetricasMes(FacturaRepositoryImpl(session)).execute(
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            zona_id=zona_id,
            poblacion=_poblacion_de(solo_estandar),
        )

    resultado = await cacheado(redis_cache, key, 300, calcular)
    return MetricasMesResponse(**resultado)


@router.delete("/cache/clear")
async def limpiar_cache(
    pattern: str = Query(
        "metricas:*",
        description="Patrón de keys a eliminar"
    )
):
    """Limpia el caché por patrón de keys.

    Ejemplos: `metricas:*` (default) o `ranking:*` para invalidar el snapshot del ranking.
    """
    
    deleted = await _cache_ranking.clear_pattern(pattern)
    
    return {
        "message": "Cache limpiado exitosamente",
        "keys_deleted": deleted,
    }



@router.get("/user/{usuario_id}/history")
async def obtener_historial_usuario_endpoint(
    usuario_id: int,
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Obtiene historial COMPLETO de pagos de un usuario con score.
    
    ✅ El análisis se hace sobre TODAS las facturas históricas del usuario.
    
    Retorna:
    - Score general (0-100) basado en historial completo
    - Nivel de riesgo
    - Facturas agrupadas por mes
    - Distribución por período de pago
    """
    
    key = cache_key(
        "user", usuario_id, "history", "complete", solo_estandar=solo_estandar
    )

    async def calcular():
        return await ObtenerHistorialUsuario(FacturaRepositoryImpl(session)).execute(
            usuario_id=usuario_id, poblacion=_poblacion_de(solo_estandar)
        )

    return await cacheado(redis_cache, key, 600, calcular)


@router.get("/annual-analysis/{año}")
async def obtener_analisis_anual_endpoint(
    año: int = Path(..., ge=2020, le=2030, description="Año a analizar"),
    zona_id: int | None = Query(None, description="Filtrar por zona"),
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Análisis completo de un año mes a mes.
    
    Retorna:
    - Resumen anual
    - Métricas mensuales
    - Tendencias por período
    """
    
    key = cache_key("annual", año, zona_id or "all", solo_estandar=solo_estandar)

    async def calcular():
        return await ObtenerAnalisisAnual(FacturaRepositoryImpl(session)).execute(
            año=año, zona_id=zona_id, poblacion=_poblacion_de(solo_estandar)
        )

    return await cacheado(redis_cache, key, 1800, calcular)


@router.get("/top-users")
async def obtener_top_usuarios_endpoint(
    fecha_inicio: date = Query(..., description="Fecha inicio"),
    fecha_fin: date = Query(..., description="Fecha fin"),
    limite: int = Query(100, ge=1, le=1000, description="Cantidad de usuarios"),
    orden: str = Query("mejor", pattern="^(mejor|peor)$", description="Ordenar por mejor o peor"),
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Ranking de usuarios por score de comportamiento de pago.
    
    Parámetros:
    - orden: "mejor" (score alto) o "peor" (score bajo)
    - limite: Cantidad de usuarios a retornar
    """
    
    key = cache_key(
        "top", fecha_inicio, fecha_fin, limite, orden, solo_estandar=solo_estandar
    )

    async def calcular():
        return await FacturaRepositoryImpl(session).obtener_top_usuarios(
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            limite=limite,
            orden=orden,
            poblacion=_poblacion_de(solo_estandar),
        )

    resultado = await cacheado(redis_cache, key, 300, calcular)
    return {
        "periodo": f"{fecha_inicio} a {fecha_fin}",
        "orden": orden,
        "solo_estandar": solo_estandar,
        "total_usuarios": len(resultado),
        "usuarios": resultado,
    }


# Una sola instancia por worker: el memo persiste entre peticiones.
_cache_ranking = CacheConMemo(redis_cache)


def get_cache() -> CachePort:
    """Dependencia: caché de la aplicación."""
    return _cache_ranking


def get_ranking_use_case(
    session: AsyncSession = Depends(get_db_session),
    cache: CachePort = Depends(get_cache),
) -> ObtenerRankingGlobal:
    """Dependencia: caso de uso del ranking (dueño del snapshot cacheado)."""
    return ObtenerRankingGlobal(
        RankingRepositoryImpl(session),
        cache,
        get_settings().score_umbral_minimo_facturas,
    )


@router.get("/global-ranking")
async def obtener_ranking_global_endpoint(
    pagina: int = Query(1, ge=1, description="Número de página"),
    por_pagina: int = Query(50, ge=1, le=100, description="Registros por página"),
    orden: str = Query(
        "peor",
        pattern="^(mejor|peor)$",
        description="Ordenar por mejor o peor score"
    ),
    buscar: str | None = Query(
        None, max_length=100, description="Buscar por nombre o cédula"
    ),
    nivel_riesgo: str | None = Query(
        None,
        pattern="^(CRITICO|ALTO|MEDIO|BAJO)$",
        description="Filtrar por nivel de riesgo"
    ),
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    use_case: ObtenerRankingGlobal = Depends(get_ranking_use_case),
):
    """
    Ranking global de usuarios con paginación y filtros.
    
    **Filtros disponibles**:
    - `buscar`: Busca por nombre o cédula del cliente
    - `nivel_riesgo`: CRITICO, ALTO, MEDIO, BAJO
    - `orden`: "peor" (críticos primero) o "mejor" (mejores primero)
    
    **Paginación**:
    - `pagina`: Número de página (default: 1)
    - `por_pagina`: Registros por página (max: 100, default: 50)
    
    **Ejemplo**:
```
    GET /analytics/global-ranking?orden=peor&nivel_riesgo=CRITICO&pagina=1&por_pagina=20
```
    """
    
    return await use_case.execute(
        pagina=pagina,
        por_pagina=por_pagina,
        orden=orden,
        buscar=buscar,
        nivel_riesgo=nivel_riesgo,
        poblacion=Poblacion.ESTANDAR if solo_estandar else Poblacion.TODOS,
    )



@router.get("/global-stats")
async def obtener_estadisticas_globales(
    solo_estandar: bool = Query(True, description=SOLO_ESTANDAR_DESC),
    use_case: ObtenerRankingGlobal = Depends(get_ranking_use_case),
):
    """
    Obtiene estadísticas globales agregadas de TODOS los usuarios.
    
    ✅ OPTIMIZADO: 1 sola query en lugar de 4
    
    Retorna:
    {
        "total_usuarios": 5829,
        "por_nivel_riesgo": {
            "CRITICO": 1234,
            "ALTO": 2345,
            "MEDIO": 1678,
            "BAJO": 572
        },
        "score_promedio_general": 45.8,
        "facturas_totales": 235000,
        "facturas_puntuales": 89000,
        "facturas_morosas": 146000
    }
    """
    return await use_case.estadisticas(
        Poblacion.ESTANDAR if solo_estandar else Poblacion.TODOS
    )
