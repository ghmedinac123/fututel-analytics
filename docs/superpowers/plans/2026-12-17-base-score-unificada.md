# Base del score unificada — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que las reglas de pago vivan en un solo lugar, separar el código por responsabilidad y servir el ranking y `global-stats` desde un snapshot en caché, corrigiendo los bugs encontrados.

**Architecture:**
- **Dominio** (`reglas_pago.py`): constantes y reglas, sin dependencias externas.
- **Infraestructura:** genera el SQL desde esas constantes y lee de la BD (`RankingRepository`).
- **Aplicación:**
  - Puntúa en Polars de forma vectorizada.
  - Arma un snapshot cacheado a través de un puerto `CachePort`.
- **Interfaces:** solo traducen HTTP, con un único helper de caché.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async (aiomysql, MariaDB 10.6), Polars, Redis, pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-17-base-score-unificada-design.md`

## Global Constraints

- **BD de solo lectura.** Nunca escribir en MikroWisp: ni INSERT, ni UPDATE, ni DDL, ni índices.
- **Capas:**
  - `domain` no importa `infrastructure`, `polars` ni `fastapi`.
  - `application` no importa `fastapi`.
- **Reglas de periodo**, con precedencia exacta y evaluadas en este orden:
  1. `dias <= 10` → OPTIMO (incluye adelantados `< 0`).
  2. `dias <= corte` → ACEPTABLE.
  3. `dias <= 30` → CRITICO.
  4. Si no, PENDIENTE.
- **Corte NULL o ausente** → 15.
- **Pesos:** OPTIMO 100, ACEPTABLE 75, CRITICO 40 y PENDIENTE 0. SIN_PAGO cuenta como PENDIENTE: 0 puntos y suma al total.
- **Riesgo:**
  - `total < umbral` → SIN_EVALUAR.
  - `score >= 90` → BAJO.
  - `>= 70` → MEDIO.
  - `>= 50` → ALTO.
  - Si no, CRITICO.
- **EN_PLAZO** se excluye del score. Una factura está EN_PLAZO cuando cumple las tres condiciones: no tiene pago, su estado ≠ 'pagado' (sin distinguir mayúsculas) y `DATEDIFF(CURDATE(), emitido) <= COALESCE(corte, 15)`.
- **JSON de respuesta.**
  - Se mantienen los mismos nombres y la misma estructura de campos.
  - Se eliminan `filtros.fecha_inicio` y `filtros.fecha_fin` del ranking.
  - Se añade `resumen.por_periodo.SIN_PAGO` al historial.
- **Tipos.** Los campos numéricos de la respuesta deben ser `int` o `float` nativos, también cuando vienen de la caché.
- **Snapshot.**
  - Clave `ranking:snapshot:{buscar o 'all'}:std{1|0}` y TTL de 300 s.
  - Orden peor: `score` asc, `usuario_id` asc. Orden mejor: `score` desc, `usuario_id` asc.
- **Tests.** Se ejecutan con `.venv/bin/pytest -q`. Al empezar hay 42 que pasan; ninguno puede romperse sin actualizarlo a propósito.
- **Commits.** Cada commit termina con `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Cliente con corte = 7 y pago en el día 9.** Debe contar como OPTIMO una sola vez, tanto en el SQL como en Python. El test de paridad SQLite de la Task 2 lo fija.
2. **Respuesta servida desde la caché.** `score`, `facturas_*` y `dias_mora_promedio` deben ser números, no strings. Lo fijan el test de round-trip JSON de la Task 4 y el de la Task 5.
3. **`buscar` distinto en dos peticiones seguidas.** No deben compartir snapshot. Lo fija el test de clave de la Task 5.
4. **Empates de score entre páginas.** No debe haber filas duplicadas ni faltantes al recorrer todas las páginas. Lo fija el test de paginación completa de la Task 5.
5. **Snapshot vacío porque ningún usuario cumple el filtro.** Debe devolver `total_usuarios` 0 y `filtros` completos, sin excepción. Lo fija la Task 5.

---

### Task 1: Reglas de pago en el dominio (una sola fuente)

**Files:**
- Create: `src/futuisp_analytics/domain/services/reglas_pago.py`
- Modify: `src/futuisp_analytics/domain/services/periodo_clasificador.py`
- Modify: `src/futuisp_analytics/domain/services/score_calculator.py`
- Test: `tests/unit/domain/test_reglas_pago.py`

**Interfaces:**
- Produces, en `reglas_pago.py`:
  - `DIA_OPTIMO_MAX = 10`
  - `DIA_LIMITE_CRITICO = 30`
  - `DIA_CORTE_DEFECTO = PoliticaClienteEstandar.DIAS_CORTE` (15)
  - `PESOS: dict[PeriodoPago, int]`, que incluye SIN_PAGO con valor 0
  - `UMBRALES_RIESGO: tuple[tuple[float, str], ...] = ((90, "BAJO"), (70, "MEDIO"), (50, "ALTO"))`
  - `RIESGO_MINIMO = "CRITICO"`
  - `corte_efectivo(corte: int | None) -> int`
  - `periodo_por_dias(dias: int, corte: int | None) -> PeriodoPago`
- `PeriodoClasificador.clasificar` acepta `dia_corte: int | None` y delega en `periodo_por_dias` y `corte_efectivo`.
- `ScoreCalculator` obtiene los pesos y umbrales de `reglas_pago`. Su API pública no cambia.

- [ ] **Step 1: Escribir los tests que fallan**

```python
from datetime import date
from futuisp_analytics.domain.services import reglas_pago as R
from futuisp_analytics.domain.services.periodo_clasificador import PeriodoClasificador
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago as P

def test_precedencia_corte_7():
    assert R.periodo_por_dias(9, 7) == P.OPTIMO
    assert R.periodo_por_dias(11, 7) == P.CRITICO

def test_fronteras_estandar():
    assert [R.periodo_por_dias(d, 15) for d in (-3, 10, 11, 15, 16, 30, 31)] == \
        [P.OPTIMO, P.OPTIMO, P.ACEPTABLE, P.ACEPTABLE, P.CRITICO, P.CRITICO, P.PENDIENTE]

def test_corte_none_usa_15():
    assert R.corte_efectivo(None) == 15
    assert R.periodo_por_dias(15, None) == P.ACEPTABLE

def test_clasificar_con_corte_none_no_falla():
    r = PeriodoClasificador.clasificar("No pagado", None, date(2026, 1, 1), None, hoy=date(2026, 1, 10))
    assert r == P.EN_PLAZO

def test_pesos_y_umbrales():
    assert R.PESOS[P.OPTIMO] == 100 and R.PESOS[P.ACEPTABLE] == 75
    assert R.PESOS[P.CRITICO] == 40 and R.PESOS[P.PENDIENTE] == 0 and R.PESOS[P.SIN_PAGO] == 0
    assert R.UMBRALES_RIESGO == ((90, "BAJO"), (70, "MEDIO"), (50, "ALTO"))
```

- [ ] **Step 2:** Ejecutar `.venv/bin/pytest tests/unit/domain/test_reglas_pago.py -q`. Resultado esperado: FAIL, porque el módulo no existe.
- [ ] **Step 3:** Implementar `reglas_pago.py`. Después, refactorizar `PeriodoClasificador` y `ScoreCalculator` para que no contengan ningún literal 10, 30, 100, 75, 40, 90, 70 o 50.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todos pasan, incluidos los 42 anteriores.
- [ ] **Step 5:** Hacer commit con el mensaje `refactor(domain): reglas de pago en un solo módulo`.

### Task 2: SQL de periodo generado desde el dominio + query del ranking reescrita

**Files:**
- Create: `src/futuisp_analytics/infrastructure/database/sql_periodo.py`
- Create: `src/futuisp_analytics/infrastructure/database/queries/ranking.py`, con `__init__.py` en `queries/`
- Modify: `src/futuisp_analytics/application/use_cases/obtener_ranking_global.py`. Se quita `construir_query_ranking`, y el caso de uso la importa desde su nueva ubicación hasta la Task 4.
- Test: `tests/unit/infrastructure/test_sql_periodo.py`
- Test: `tests/unit/application/test_ranking_query.py`. Se mueve a `tests/unit/infrastructure/test_ranking_query.py` y se actualiza.

**Interfaces:**
- Consumes: `reglas_pago.DIA_OPTIMO_MAX`, `DIA_LIMITE_CRITICO` y `DIA_CORTE_DEFECTO`.
- Produces:
  - `sql_corte(corte_expr: str) -> str`. Devuelve `COALESCE(<corte_expr>, 15)`.
  - `sql_periodo(dias_expr: str, corte_expr: str, pagado_expr: str) -> str`. Es un CASE que devuelve 'OPTIMO', 'ACEPTABLE', 'CRITICO' o 'PENDIENTE' con la precedencia de las Global Constraints. Cuando `pagado_expr` es falso, devuelve 'PENDIENTE'.
  - `construir_query_ranking(buscar: str | None, solo_estandar: bool) -> tuple[str, dict]`, en `queries/ranking.py`, con la misma firma de antes.
    - La subconsulta interna tiene una fila por factura, con la columna `periodo` y `dias`.
    - La consulta externa suma los periodos con `SUM(periodo = 'OPTIMO')`, etc., y devuelve las mismas columnas que hoy: `usuario_id`, `nombre`, `cedula`, `telefono`, `movil`, `correo`, `direccion`, `estado`, `total_facturas`, `facturas_optimas`, `facturas_aceptables`, `facturas_criticas`, `facturas_pendientes` y `dias_mora_promedio`.
    - `dias_mora_promedio` es igual a `AVG(CASE WHEN pagado AND dias > corte THEN dias - corte ELSE 0 END)`, con el corte vía `sql_corte`.
    - El WHERE de EN_PLAZO usa `sql_corte`.
    - Se conserva `HAVING total_facturas >= :umbral`.
    - La subconsulta de `operaciones` (MIN(fecha_pago) WHERE cobrado > 0 GROUP BY nfactura) no cambia: está medida como la variante más rápida.

- [ ] **Step 1: Escribir el test de paridad SQL↔Python con sqlite3**

En SQLite, `CASE` y `COALESCE` funcionan igual que en MariaDB.

```python
import sqlite3, itertools
from futuisp_analytics.infrastructure.database.sql_periodo import sql_periodo, sql_corte
from futuisp_analytics.domain.services.reglas_pago import periodo_por_dias

def test_paridad_sql_python():
    con = sqlite3.connect(":memory:")
    casos = list(itertools.product(range(-5, 40), [None, 7, 10, 15, 23]))
    expr = sql_periodo("d", "c", "1")
    for d, c in casos:
        (sql,) = con.execute(f"SELECT {expr} FROM (SELECT ? AS d, ? AS c)", (d, c)).fetchone()
        assert sql == periodo_por_dias(d, c).value, (d, c)

def test_sin_pago_es_pendiente():
    con = sqlite3.connect(":memory:")
    (r,) = con.execute(f"SELECT {sql_periodo('NULL', '15', '0')}").fetchone()
    assert r == "PENDIENTE"

def test_sql_corte():
    assert sql_corte("av.corteautomatico") == "COALESCE(av.corteautomatico, 15)"
```

Actualizar `test_ranking_query.py`:
- Conservar los tests del filtro estándar y de `buscar`.
- Cambiar la aserción de EN_PLAZO a `COALESCE(av.corteautomatico, 15)`.
- Añadir `test_un_solo_case_de_periodo`, que comprueba que `sql_periodo(` aparece una sola vez en la query. Para eso, comparar con el texto que genera la función.
- Añadir `test_sin_fechas`, que comprueba que no aparecen `fecha_inicio` ni `fecha_fin`.

- [ ] **Step 2:** Ejecutar `.venv/bin/pytest tests/unit/infrastructure -q`. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar `sql_periodo.py` y `queries/ranking.py`. Los literales 10 y 30 salen de `reglas_pago`, interpolados como enteros.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todos pasan.
- [ ] **Step 5:** Hacer commit con el mensaje `refactor(sql): periodo de factura generado desde reglas de dominio; corrige doble conteo corte<10`.

### Task 3: Score y riesgo vectorizados en Polars

**Files:**
- Create: `src/futuisp_analytics/application/services/__init__.py`
- Create: `src/futuisp_analytics/application/services/scoring_polars.py`
- Test: `tests/unit/application/test_scoring_polars.py`

**Interfaces:**
- Consumes: `reglas_pago.PESOS`, `UMBRALES_RIESGO` y `RIESGO_MINIMO`.
- Produces: `agregar_score(df: pl.DataFrame, umbral_minimo: int) -> pl.DataFrame`.
  - Recibe las columnas `total_facturas`, `facturas_optimas`, `facturas_aceptables`, `facturas_criticas` y `facturas_pendientes`.
  - Añade:
    - `score`, Float64 redondeado a 2 decimales, igual que `ScoreCalculator.calcular_score`. Vale 0.0 si el total es 0.
    - `nivel_riesgo`, Utf8, igual que `calcular_nivel_riesgo(score, total, umbral_minimo)`.
    - `facturas_puntuales` = óptimas.
    - `facturas_morosas` = aceptables + críticas + pendientes.

- [ ] **Step 1: Escribir el test de paridad que falla**

Usar 2.000 combinaciones aleatorias con semilla fija, con `total` entre 0 y 60 y los cuatro contadores repartidos de modo que su suma sea `<= total`. El test comprueba que:
- `score` es igual a `ScoreCalculator.calcular_score(...)`.
- `nivel_riesgo` es igual a `ScoreCalculator.calcular_nivel_riesgo(score, total, 3)` para cada fila.
- `facturas_morosas` es correcto.

Añadir además un caso límite: `total = 0` da `score` 0.0 y nivel SIN_EVALUAR.

- [ ] **Step 2:** Ejecutar `.venv/bin/pytest tests/unit/application/test_scoring_polars.py -q`. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar con `pl.when` construido a partir de `UMBRALES_RIESGO`, sin bucles en Python.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todos pasan.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(application): scoring vectorizado en Polars con paridad al dominio`.

### Task 4: RankingRepository + helper único filas→DataFrame + tipos nativos

**Files:**
- Create: `src/futuisp_analytics/infrastructure/database/dataframe.py`
- Create: `src/futuisp_analytics/application/ports/ranking_repository.py`
- Create: `src/futuisp_analytics/infrastructure/database/repositories/ranking_repository_impl.py`
- Modify: `src/futuisp_analytics/infrastructure/ml/feature_extractor.py`. Los 3 `pl.DataFrame({col: [...]})` pasan a usar el helper; es un cambio mecánico que no altera nada más.
- Test: `tests/unit/infrastructure/test_dataframe_helper.py`
- Test: `tests/unit/infrastructure/test_ranking_repository.py`

**Interfaces:**
- Produces:
  - `resultado_a_dataframe(result) -> pl.DataFrame`. Recibe un `CursorResult` y devuelve un DataFrame vacío con las columnas de `result.keys()` cuando no hay filas.
    - Convierte `Decimal` a Float64.
    - Usa `infer_schema_length=None`.
  - Puerto `RankingRepository(Protocol)` con el método `async def obtener_contadores(self, buscar: str | None, solo_estandar: bool, umbral: int) -> pl.DataFrame`.
  - `RankingRepositoryImpl(session)`, que implementa el puerto con `construir_query_ranking` y la normalización que hoy hace `ObtenerRankingGlobal._obtener_contadores_facturas`:
    - Rellena con "Sin cédula" / "Sin teléfono" / "Sin correo" / "Sin dirección" los campos vacíos.
    - Calcula el teléfono como móvil y, si falta, teléfono.
    - Convierte `dias_mora_promedio` a Float64, rellena los nulos con 0 y redondea a 1 decimal.

- [ ] **Step 1: Escribir los tests que fallan**
  - Con un result falso (un objeto con `.fetchall()` y `.keys()`), `Decimal("3.25")` debe salir como `float`, y el caso vacío debe conservar las columnas.
  - Para el repositorio, usar una sesión falsa que devuelva filas con `Decimal` y `None`. Comprobar los rellenos, que el teléfono prefiera el móvil y que `json.loads(json.dumps(df.to_dicts(), default=str))` conserve `dias_mora_promedio` como `float` (bug de la caché).
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar. Quitar `_obtener_contadores_facturas` y `_calcular_scores_polars` de `ObtenerRankingGlobal`. Hasta la Task 5, el caso de uso puede llamar provisionalmente al repositorio y a `agregar_score`.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todos pasan. Adaptar `test_ranking_vacio.py` para que haga mock del repositorio.
- [ ] **Step 5:** Hacer commit con el mensaje `refactor: RankingRepository y helper único de DataFrame; tipos nativos`.

### Task 5: Caso de uso del ranking con snapshot cacheado

**Files:**
- Create: `src/futuisp_analytics/application/ports/cache.py`
- Modify: `src/futuisp_analytics/application/use_cases/obtener_ranking_global.py`, que se reescribe.
- Test: `tests/unit/application/test_ranking_snapshot.py`. Sustituye a `test_ranking_vacio.py`, que se elimina, y mantiene su caso.

**Interfaces:**
- Consumes: `RankingRepository` y `agregar_score`.
- Produces:
  - Puerto `CachePort(Protocol)` con `async get(key) -> Any | None` y `async set(key, value, ttl: int | None = None) -> bool`. `RedisCache` ya cumple este protocolo.
  - `clave_snapshot(buscar: str | None, solo_estandar: bool) -> str`. Devuelve `ranking:snapshot:{buscar or 'all'}:std{1|0}`.
  - `ObtenerRankingGlobal(repo: RankingRepository, cache: CachePort, umbral_minimo: int)`:
    - `async snapshot(buscar, solo_estandar) -> list[dict]`. Lee la caché; si falla, calcula con un `asyncio.Lock` por clave (un diccionario a nivel de módulo) y vuelve a leer la caché dentro del lock. Ordena por peor (`score` asc, `usuario_id` asc), guarda con TTL de 300 y devuelve el resultado. Las filas tienen exactamente las 13 columnas de salida actuales.
    - `async execute(pagina=1, por_pagina=50, orden="peor", buscar=None, nivel_riesgo=None, solo_estandar=True) -> dict`. Devuelve la misma forma de respuesta que hoy, sin las claves de fecha en `filtros`, y limita `por_pagina` a un máximo de 100.
    - `async estadisticas(solo_estandar) -> dict`. Devuelve exactamente las claves actuales de `global-stats` (`solo_estandar`, `total_usuarios`, `por_nivel_riesgo{CRITICO,ALTO,MEDIO,BAJO}`, `score_promedio_general` redondeado a 1, `facturas_totales`, `facturas_puntuales`, `facturas_morosas`) a partir de `snapshot(None, solo_estandar)`.
  - Se elimina `sin_limite`.

- [ ] **Step 1: Escribir los tests que fallan.** Usar un repositorio falso que cuente sus llamadas y una caché falsa en memoria que serialice con `json.dumps(default=str)` y `json.loads` (round-trip real). Tests:
  - `test_segunda_llamada_no_consulta_bd`: execute página 1, luego página 2 y `estadisticas`. El repositorio se llama 1 vez.
  - `test_buscar_distinto_no_comparte_snapshot`: las claves difieren y el repositorio se llama 2 veces.
  - `test_paginacion_completa_sin_duplicados`: 7 usuarios con scores empatados y `por_pagina=3`. La unión de las páginas da los 7 `usuario_id` sin repetidos, en ambos órdenes.
  - `test_orden_mejor_desempata_por_id`.
  - `test_tipos_nativos_desde_cache`: en la segunda lectura, `score` y `dias_mora_promedio` son `float` y `facturas_morosas` es `int`.
  - `test_vacio`: el repositorio devuelve un DataFrame vacío. `total_usuarios` es 0, `filtros` contiene `buscar`, `nivel_riesgo` y `solo_estandar`, y `estadisticas` da `total_usuarios` 0 y `score_promedio_general` 0.
  - `test_concurrencia_una_consulta`: `asyncio.gather` de 5 `snapshot()` fríos produce 1 llamada al repositorio.
  - `test_filtra_nivel_riesgo`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todos pasan.
- [ ] **Step 5:** Hacer commit con el mensaje `feat: ranking y global-stats servidos desde snapshot cacheado`.

### Task 6: Endpoints delgados, helper de caché y limpieza

**Files:**
- Modify: `src/futuisp_analytics/interfaces/api/v1/endpoints/analytics.py`
- Modify: `src/futuisp_analytics/interfaces/api/v1/endpoints/ml.py`. Solo los imports y `regex` si existiera; la lógica de ML se queda como está.
- Modify: `src/futuisp_analytics/interfaces/api/v1/schemas/*.py`. Cambiar `Field(example=...)` por `Field(examples=[...])`.
- Modify: `src/futuisp_analytics/infrastructure/cache/redis_cache.py`. Cambiar `print` por `logger.warning`.
- Modify: `src/futuisp_analytics/application/use_cases/obtener_historial_usuario.py`. Añadir `SIN_PAGO` a `por_periodo`.
- Test: `tests/unit/interfaces/test_analytics_endpoints.py`
- Test: `tests/unit/application/test_obtener_historial_usuario.py`, ampliado.

**Interfaces:**
- Consumes: `ObtenerRankingGlobal` y `CachePort`.
- Produces:
  - `async def cacheado(cache, key: str, ttl: int, calcular: Callable[[], Awaitable[Any]]) -> Any`, en `interfaces/api/v1/cache_helper.py`. Devuelve el valor de la caché si `is not None`; si no, lo calcula, lo guarda y lo devuelve. Lo usan payment-behavior, history, annual, top-users y model batch si aplica.
  - Dependencias de FastAPI `get_cache()`, que devuelve `redis_cache`, y `get_ranking_use_case(session, cache)`.
  - `global-ranking` y `global-stats` delegan en el caso de uso sin una caché propia adicional.
  - `global-ranking` deja de declarar `fecha_inicio` y `fecha_fin`.
  - Los imports van a nivel de módulo.
  - `regex=` pasa a `pattern=`.
  - La docstring de `/cache/clear` documenta `pattern=ranking:*`.

- [ ] **Step 1: Escribir los tests que fallan**
  - Tests de `cacheado`:
    - Un acierto no llama a `calcular`.
    - Un fallo lo llama una vez y guarda el resultado.
    - Un valor cacheado falsy pero no None, como `{}`, cuenta como acierto.
  - Tests de los endpoints con `fastapi.testclient.TestClient` y `app.dependency_overrides`:
    - Sobrescribir `get_ranking_use_case` con un caso de uso falso.
    - `/api/v1/analytics/global-ranking?fecha_inicio=2026-01-01` responde 200 y `filtros` no tiene `fecha_inicio`.
    - `orden=otro` responde 422.
  - Test del historial: una factura SIN_PAGO aparece en `por_periodo["SIN_PAGO"]` y cuenta en `total_facturas`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q -W error::DeprecationWarning -p no:cacheprovider`. Resultado esperado: todos pasan. Ejecutar también `.venv/bin/pytest -q 2>&1 | tail -1`: las advertencias deben bajar de 61 a como mucho 10 y quedar solo las de terceros. Ejecutar `.venv/bin/ruff check src`: sin errores nuevos en los archivos tocados.
- [ ] **Step 5:** Hacer commit con el mensaje `refactor(api): endpoints delgados, helper de caché único, fin de deprecaciones`.

---

## Verificación final (controlador, no implementador)

Se ejecuta en el contenedor de producción, en solo lectura, sobre el código nuevo, con un script en el scratchpad que llama a los casos de uso con una caché nula:

1. `estadisticas(True)` debe ser idéntico al `global-stats?solo_estandar=true` actual: total 5.533, score 86,9, 105 CRITICO, sujeto a los datos del día. Para que la comparación sea justa, se capturan los dos el mismo día y a la misma hora.
2. `estadisticas(False)`: las diferencias solo pueden estar en los clientes con corte < 10. Se cuentan y se documentan.
3. El historial de 20 clientes al azar debe dar el mismo score antes y después.
4. Tiempos: el snapshot en frío tarda alrededor de 3,5 s, y una página o las estadísticas con snapshot caliente, por debajo de 100 ms.
