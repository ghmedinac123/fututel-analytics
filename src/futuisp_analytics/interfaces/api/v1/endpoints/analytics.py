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

SOLO_ESTANDAR_DESC = "Obsoleto: use `poblacion` (true = estandar, false = todos)"
POBLACION_DESC = (
    "Población de clientes: `estandar` (diapago=2 y corteautomatico=15, sin promesa de pago), "
    "`con_gracia` (cualquier plantilla, sin promesa de pago; por defecto) o `todos` (sin filtro). "
    "Gana sobre `solo_estandar`."
)


def cache_key(prefijo: str, *partes, poblacion: Poblacion) -> str:
    """Construye la clave de caché terminando en la población (`:pob:<valor>`)."""
    base = ":".join([prefijo, *(str(p) for p in partes)])
    return f"{base}:pob:{poblacion.value}"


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
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Obtiene análisis de comportamiento de pagos.
    
    Clasifica los pagos en períodos:
    - OPTIMO: pagó del día de emisión al día 10, o por adelantado
    - ACEPTABLE: pagó del día 11 hasta su fecha de suspensión (vencimiento + días de gracia del cliente)
    - CRITICO: pagó después de su suspensión (hasta 14 días)
    - PENDIENTE: Facturas sin pagar
    """
    
    pob = Poblacion.resolver(poblacion, solo_estandar)
    key = cache_key(
        "metricas", fecha_inicio, fecha_fin, zona_id or "all",
        poblacion=pob,
    )

    async def calcular():
        return await ObtenerMetricasMes(FacturaRepositoryImpl(session)).execute(
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            zona_id=zona_id,
            poblacion=pob,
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
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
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
    
    pob = Poblacion.resolver(poblacion, solo_estandar)
    key = cache_key(
        "user", usuario_id, "history", "complete", poblacion=pob
    )

    async def calcular():
        return await ObtenerHistorialUsuario(FacturaRepositoryImpl(session)).execute(
            usuario_id=usuario_id, poblacion=pob
        )

    return await cacheado(redis_cache, key, 600, calcular)


@router.get("/annual-analysis/{anio}")
async def obtener_analisis_anual_endpoint(
    anio: int = Path(..., ge=2020, le=2030, description="Año a analizar"),
    zona_id: int | None = Query(None, description="Filtrar por zona"),
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Análisis completo de un año mes a mes.
    
    Retorna:
    - Resumen anual
    - Métricas mensuales
    - Tendencias por período
    """
    
    pob = Poblacion.resolver(poblacion, solo_estandar)
    key = cache_key("annual", anio, zona_id or "all", poblacion=pob)

    async def calcular():
        return await ObtenerAnalisisAnual(FacturaRepositoryImpl(session)).execute(
            año=anio, zona_id=zona_id, poblacion=pob
        )

    return await cacheado(redis_cache, key, 1800, calcular)


@router.get("/top-users")
async def obtener_top_usuarios_endpoint(
    fecha_inicio: date = Query(..., description="Fecha inicio"),
    fecha_fin: date = Query(..., description="Fecha fin"),
    limite: int = Query(100, ge=1, le=1000, description="Cantidad de usuarios"),
    orden: str = Query("mejor", pattern="^(mejor|peor)$", description="Ordenar por mejor o peor"),
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Ranking de usuarios por score de comportamiento de pago.
    
    Parámetros:
    - orden: "mejor" (score alto) o "peor" (score bajo)
    - limite: Cantidad de usuarios a retornar
    """
    
    pob = Poblacion.resolver(poblacion, solo_estandar)
    key = cache_key(
        "top", fecha_inicio, fecha_fin, limite, orden, poblacion=pob
    )

    async def calcular():
        return await FacturaRepositoryImpl(session).obtener_top_usuarios(
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            limite=limite,
            orden=orden,
            poblacion=pob,
        )

    resultado = await cacheado(redis_cache, key, 300, calcular)
    return {
        "periodo": f"{fecha_inicio} a {fecha_fin}",
        "orden": orden,
        "poblacion": pob.value,
        "solo_estandar": pob is Poblacion.ESTANDAR,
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
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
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
    
    pob = Poblacion.resolver(poblacion, solo_estandar)
    return await use_case.execute(
        pagina=pagina,
        por_pagina=por_pagina,
        orden=orden,
        buscar=buscar,
        nivel_riesgo=nivel_riesgo,
        poblacion=pob,
    )



@router.get("/global-stats")
async def obtener_estadisticas_globales(
    poblacion: Poblacion | None = Query(None, description=POBLACION_DESC),
    solo_estandar: bool | None = Query(
        None, deprecated=True, description=SOLO_ESTANDAR_DESC
    ),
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
    return await use_case.estadisticas(Poblacion.resolver(poblacion, solo_estandar))
