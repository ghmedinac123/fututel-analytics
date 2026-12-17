# Filtro `solo_estandar` + correcciones del score — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Excluir del score, métricas y modelo de churn a los clientes con fecha de pago especial o con promesa de pago (tabla `credito`), con `solo_estandar=true` por defecto, y corregir pagos adelantados y facturas aún en plazo.

**Architecture:** La regla "cliente estándar" vive en el dominio (`PoliticaClienteEstandar`). La infraestructura la traduce a SQL (texto crudo y expresión SQLAlchemy) desde un único módulo. Cada caso de uso/endpoint recibe `solo_estandar` y lo pasa hasta la query.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async (aiomysql), Polars, Redis, pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-filtro-clientes-estandar-design.md`

## Global Constraints
- Solo SELECT. Ningún INSERT/UPDATE/DELETE en la base.
- Cliente estándar = `tblavisouser.diapago = 2` AND `tblavisouser.corteautomatico = 15` AND sin fila en `credito` (`credito.idcliente = usuarios.id`).
- `solo_estandar: bool = True` por defecto en todo.
- Pesos 100/75/40/0 y umbrales de riesgo NO cambian. Forma de respuestas JSON NO cambia (solo se agregan claves).
- Corte: ACEPTABLE si días desde emisión 11..corteautomatico; CRÍTICO desde corteautomatico+1 hasta 30.
- No hacer `git commit`: el árbol tiene trabajo sin commitear del usuario (staged y unstaged). Dejar los cambios en el working tree.
- Tests: `.venv/bin/python -m pytest` (instalar dev deps con `uv pip install -e ".[dev]"` si falta pytest).

## Review Focus
1. Cliente con `corteautomatico=15` pero `diapago=3` → NO estándar (prueba en Task 1).
2. Factura no pagada emitida hoy, o el día del corte exacto (días = corteautomatico → EN_PLAZO; corteautomatico+1 → PENDIENTE) (Task 2).
3. Pago con fecha anterior a la emisión → ÓPTIMO tanto en Python como en SQL del ranking (Tasks 2 y 4).
4. Cache: `solo_estandar=true` y `false` no deben compartir clave Redis (Task 5).
5. Historial de un cliente no estándar con `solo_estandar=true` → mensaje claro, no 500 (Task 3).

---

### Task 1: Política de cliente estándar + traducción a SQL

**Files:**
- Create: `src/futuisp_analytics/domain/services/politica_cliente_estandar.py`
- Create: `src/futuisp_analytics/infrastructure/database/filtro_cliente_estandar.py`
- Modify: `src/futuisp_analytics/infrastructure/database/models.py` (agregar `diapago` a `TblAvisoUser`, modelo `Credito` tabla `credito`: `id`, `idcliente`)
- Test: `tests/unit/domain/test_politica_cliente_estandar.py`, `tests/unit/infrastructure/test_filtro_cliente_estandar.py`

**Interfaces — Produces:**
- `PoliticaClienteEstandar.DIA_PAGO = 2`, `.DIAS_CORTE = 15`, `PoliticaClienteEstandar.es_estandar(dia_pago: int, corte_automatico: int, tiene_credito: bool) -> bool`
- `filtro_estandar_sql(alias_usuario: str = "u", alias_aviso: str = "a") -> str` → `"(a.diapago = 2 AND a.corteautomatico = 15 AND NOT EXISTS (SELECT 1 FROM credito cr WHERE cr.idcliente = u.id))"` (valores tomados de la política, no literales)
- `condicion_estandar_orm() -> ColumnElement[bool]` usando `TblAvisoUser`, `Usuario`, `Credito`

- [ ] Step 1: tests `test_default_es_estandar` (2,15,False → True), `test_con_credito_no_es_estandar` (2,15,True → False), `test_diapago_especial_no_es_estandar` (3,15,False → False), `test_corte_especial_no_es_estandar` (2,23,False → False); `test_sql_usa_alias` (`filtro_estandar_sql("u","av")` contiene `av.diapago = 2`, `av.corteautomatico = 15`, `cr.idcliente = u.id`); `test_condicion_orm_compila` (compilar con dialecto mysql y `literal_binds` contiene `diapago`, `corteautomatico`, `credito`).
- [ ] Step 2: correr, ver FAIL (import error).
- [ ] Step 3: implementar.
- [ ] Step 4: correr, ver PASS.

### Task 2: Clasificador — pago adelantado y factura en plazo

**Files:**
- Modify: `src/futuisp_analytics/domain/value_objects/periodo_pago.py` (nuevo `EN_PLAZO = "EN_PLAZO"`, descripción "Factura sin pagar dentro del plazo", rendimiento 0)
- Modify: `src/futuisp_analytics/domain/services/periodo_clasificador.py`
- Test: `tests/unit/domain/test_periodo_clasificador.py`

**Interfaces — Produces:** `PeriodoClasificador.clasificar(estado_factura, fecha_pago, fecha_emision, dia_corte, hoy: date | None = None) -> PeriodoPago` (`hoy` default `date.today()`).

Reglas: pago con días < 0 → OPTIMO. Sin pago y `(hoy - fecha_emision).days <= dia_corte` → EN_PLAZO (aplica a cualquier estado no pagado). Resto igual.

- [ ] Step 1: tests con emisión `date(2026,12,1)`, corte 15: pago 12-05 → OPTIMO; pago 11-28 → OPTIMO; pago 12-16 (15 días) → ACEPTABLE; pago 12-17 (16 días) → CRITICO; pago 12-31 (30) → CRITICO; pago 2027-01-02 → PENDIENTE; sin pago "No pagado" hoy=12-16 → EN_PLAZO; hoy=12-17 → PENDIENTE.
- [ ] Step 2: FAIL. Step 3: implementar. Step 4: PASS (y los de Task 1).

### Task 3: Repositorio + casos de uso de facturas con `solo_estandar` y EN_PLAZO fuera del score

**Files:**
- Modify: `application/ports/factura_repository.py` (todos los métodos: `solo_estandar: bool = True`)
- Modify: `infrastructure/database/repositories/factura_repository_impl.py` (aplica `condicion_estandar_orm()` si `solo_estandar`; en `obtener_top_usuarios` las facturas EN_PLAZO no cuentan; SIN_PAGO sigue contando como pendiente)
- Modify: `application/use_cases/obtener_metricas_mes.py`, `obtener_historial_usuario.py`, `obtener_analisis_anual.py` (aceptan y pasan `solo_estandar`)
- Test: `tests/unit/application/test_obtener_historial_usuario.py` (repo falso en memoria)

Historial: `total_facturas` excluye EN_PLAZO; `por_periodo` agrega `EN_PLAZO`; si no hay facturas y `solo_estandar` → `{"usuario_id", "mensaje": "Cliente no estándar (fecha de pago especial o promesa de pago) o sin facturas. Use solo_estandar=false para verlo.", "score": None}`.

- [ ] Step 1: tests: `test_en_plazo_no_cuenta_en_score` (1 OPTIMO + 1 EN_PLAZO → total_facturas 1, score 100); `test_pasa_solo_estandar_al_repo` (repo falso registra el flag; `execute(1, solo_estandar=False)` → repo recibió False); `test_sin_facturas_mensaje`.
- [ ] Step 2: FAIL. Step 3: implementar. Step 4: PASS.

### Task 4: Ranking global SQL

**Files:**
- Modify: `application/use_cases/obtener_ranking_global.py`
- Test: `tests/unit/application/test_ranking_query.py`

**Interfaces:** extraer `construir_query_ranking(buscar: str | None, solo_estandar: bool) -> tuple[str, dict]` (función de módulo) usada por `_obtener_contadores_facturas`; `execute(..., solo_estandar: bool = True)`; `filtros` de la respuesta agrega `"solo_estandar"`.

Cambios SQL: alias `av` → `filtro_estandar_sql("u","av")` cuando `solo_estandar`; ÓPTIMO = `DATEDIFF(...) <= 10` (incluye negativos); facturas sin pago con `DATEDIFF(CURDATE(), f.emitido) <= av.corteautomatico` se excluyen de la query (condición en el WHERE: `NOT (op.fecha_pago IS NULL AND DATEDIFF(CURDATE(), f.emitido) <= av.corteautomatico)`).

- [ ] Step 1: tests: `test_query_incluye_filtro_estandar`, `test_query_sin_filtro_si_false`, `test_optimo_incluye_adelantados` (no contiene `BETWEEN 0 AND 10`, contiene `<= 10`), `test_excluye_en_plazo`.
- [ ] Step 2: FAIL. Step 3: implementar. Step 4: PASS.

### Task 5: Endpoints analytics — parámetro y caché

**Files:**
- Modify: `interfaces/api/v1/endpoints/analytics.py`
- Test: `tests/unit/interfaces/test_cache_keys.py`

**Interfaces:** función de módulo `cache_key(prefijo: str, *partes, solo_estandar: bool) -> str` que termina en `:std1`/`:std0`; los 6 endpoints usan `solo_estandar: bool = Query(True, description="Solo clientes con plantilla por defecto (corte día 17) y sin promesa de pago")`. `/cache/clear` sin cambios.

- [ ] Step 1: test `test_cache_key_distingue_flag`. Step 2: FAIL. Step 3: implementar en los 6 endpoints. Step 4: PASS + `python -c "import futuisp_analytics.interfaces.api.main"` sin error.

### Task 6: Churn (ML) con `solo_estandar`

**Files:**
- Modify: `infrastructure/ml/feature_extractor.py` (`_build_training_query(meses, min_facturas, solo_estandar: bool = True)` agrega `AND {filtro_estandar_sql("u","a")}` tras el filtro de `fecha_retirado`; `extract_training_data(..., solo_estandar=True)`; `extract_active_users_features(..., solo_estandar=True)`; `_build_user_query` usa `solo_estandar=False`)
- Modify: `application/use_cases/entrenar_modelo_churn.py`, `predecir_churn.py` (pasan el flag), `interfaces/api/v1/endpoints/ml.py` (`train/churn` y `predict/churn/batch` con `solo_estandar: bool = Query(True)`; clave de caché batch agrega `:std1/0`)
- Test: `tests/unit/infrastructure/test_feature_extractor_query.py`

- [ ] Step 1: tests: training query con True contiene `a.diapago = 2`; con False no; user query no lo contiene; active users query con True lo contiene. (Instanciar extractor con `session=None`.)
- [ ] Step 2: FAIL. Step 3: implementar. Step 4: PASS.

### Task 7: Verificación contra la réplica (solo lectura)

- [ ] Correr toda la suite: `.venv/bin/python -m pytest -q` → todo PASS.
- [ ] Levantar la API local en otro puerto (p.ej. 12099) con variables DB de `/var/www/html/admin/ajax/db/config.php` (host 127.0.0.1) y Redis local; llamar `global-stats` con `solo_estandar=true` y `false`, `global-ranking`, `payment-behavior` del mes, y `user/{id}/history` de un cliente con crédito. Reportar los números antes/después.
- [ ] Reentrenar churn con `solo_estandar=true` en la instancia local y reportar métricas vs `models/metadata.json` actual. (No pisar el modelo de producción sin confirmación del usuario.)
- [ ] No desplegar: pedir confirmación al usuario.
