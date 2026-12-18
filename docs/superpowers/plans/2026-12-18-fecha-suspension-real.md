# Fecha de suspensión real por cliente — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** el score, el ranking, las métricas, el historial y el churn clasifican cada factura contra su fecha de suspensión real: vencimiento de la factura + gracia del cliente, leídos de la BD. La población por defecto incluye a los clientes con gracia especial.

**Arquitectura:**
- Toda la regla se expresa en **desfases en días desde la emisión**:
  - `dias_pago = fp − emitido`;
  - `dias_suspension = desfase_vencimiento + corte`.
- Las tres implementaciones (dominio, SQL y Polars) comparten la misma aritmética entera y las mismas constantes del dominio. El SQL y Polars se prueban en paridad con el dominio: el SQL con sqlite, como ya hace `tests/unit/infrastructure/test_sql_periodo.py`.
- La población (`estandar` / `con_gracia` / `todos`) es un value object del dominio. La infraestructura la traduce a SQL y ORM.

**Stack:** Python 3.12, FastAPI, SQLAlchemy async, MariaDB (solo lectura), Polars, pytest (`.venv/bin/pytest -q -W error`).

**Spec:** `docs/superpowers/specs/2026-12-18-fecha-suspension-real-design.md`. Incluye la sección "Aclaraciones tras la revisión del constructor".

## Restricciones globales

- La BD de MikroWisp es de **solo lectura**: solo `SELECT`, sin índices ni escrituras.
- Respaldos documentados:
  - si `corteautomatico` es nulo, se usa 15 (`PoliticaClienteEstandar.DIAS_CORTE`);
  - si `diapago` es nulo o ≤ 0, se usa 2 (`PoliticaClienteEstandar.DIA_PAGO`).
- Vencimiento válido: no nulo y `0 ≤ vencimiento − emitido ≤ 31` (`VENCIMIENTO_MAX_DIAS = 31`).
- Respaldo del desfase de vencimiento cuando no es válido: `max(min(diapago, dias_del_mes_de_emision) − dia_de_emision, 0)`.
- Períodos, con `d = dias_pago` y `s = dias_suspension`:

  | Período | Condición |
  |---|---|
  | ÓPTIMO | `d < 10` y `d ≤ s` (días 1 a 10 contando el de emisión, o pago adelantado) |
  | ACEPTABLE | `d ≤ s` (del día 11 hasta el día de suspensión incluido) |
  | CRÍTICO | `d ≤ s + 14` |
  | PENDIENTE | En otro caso |

  Constantes: `DIAS_OPTIMO = 10` (sustituye a `DIA_OPTIMO_MAX`; la condición es `d < DIAS_OPTIMO`), `DIAS_CRITICO_TRAS_SUSPENSION = 14`.
- Sin pago:
  - EN_PLAZO si `dias_hoy ≤ s` y el estado no es "pagado";
  - si no, PENDIENTE o SIN_PAGO, como hoy.
- Mora: `max(d − s, 0)` si hay pago, y 0 si no.
- Vencida (churn): sin pago antes de `T` y `(T − emitido) > s` (vencida desde el día siguiente a la suspensión).
- "Pagado": `fp` es la fecha (sin hora) de `MIN(operaciones.fecha_pago)` con `cobrado > 0`. Siguen los filtros actuales `estado <> 'Anulado'` y `total > 0`.
- Población:

  | Valor | Quién entra |
  |---|---|
  | `estandar` | `diapago`=2 y `corteautomatico`=15, sin fila en `credito` |
  | `con_gracia` (defecto) | Cualquier plantilla, sin fila en `credito` |
  | `todos` | Sin filtro |

- Parámetro de la API:
  - `poblacion` gana sobre `solo_estandar`;
  - `solo_estandar=true` pasa a `estandar` y `false` a `todos`;
  - si no llega ninguno, se usa `con_gracia`.
- Claves de caché: terminan en `:pob:<valor>`.
- Las respuestas que hoy tienen `"solo_estandar"` lo conservan (`true` solo si `estandar`) y añaden `"poblacion"`.
- Mensaje 404 del historial: `"Use poblacion=todos para verlo."`
- Hexagonal: `domain` no importa nada de fuera, y `application/churn` no importa fastapi, sqlalchemy ni infrastructure.
- Commits con el trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Puntos de revisión

1. **`vencimiento` problemático** (nulo, `0000-00-00`, anterior a la emisión o más de 31 días después): se usa el respaldo por `diapago`. Prueba en la tarea 1 (dominio) y en las paridades de las tareas 2 (SQL) y 6 (Polars).
2. **`diapago` 31 con emisión en febrero, o `diapago` nulo o 0**: se acota al fin de mes o se usa 2. Prueba en la tarea 1 y en las paridades.
3. **Pago adelantado** (`fp < emitido`, `d` negativo): ÓPTIMO. Prueba en la tarea 1.
4. **Fecha de pago con hora** (`datetime`): se compara por fecha. Pruebas en las tareas 1 y 4, y en el SQL, donde `DATEDIFF` ignora la hora.
5. **Metadata de un modelo viejo sin `poblacion`**: se traduce desde `solo_estandar`. Prueba en la tarea 7.

---

### Tarea 1: Regla de dominio por fecha de suspensión y población

**Archivos:**
- Modificar: `src/futuisp_analytics/domain/services/reglas_pago.py`
- Modificar: `src/futuisp_analytics/domain/services/periodo_clasificador.py`
- Crear: `src/futuisp_analytics/domain/value_objects/poblacion.py`
- Pruebas:
  - `tests/unit/domain/test_reglas_pago.py`
  - `tests/unit/domain/test_periodo_clasificador.py`
  - `tests/unit/domain/test_poblacion.py`

**Interfaces que produce:**
- En `reglas_pago`:
  - `DIA_PAGO_DEFECTO = PoliticaClienteEstandar.DIA_PAGO`
  - `VENCIMIENTO_MAX_DIAS = 31`
  - `DIAS_CRITICO_TRAS_SUSPENSION = 14`
  - `DIA_LIMITE_CRITICO` y `periodo_por_dias` se conservan hasta la tarea 2, que los elimina junto con su último uso (`sql_periodo`).
  - `diapago_efectivo(diapago: int | None) -> int`
  - `desfase_vencimiento(dif_vencimiento: int | None, diapago: int | None, dia_emision: int, dias_mes: int) -> int`
  - `dias_suspension(dif_vencimiento: int | None, diapago: int | None, dia_emision: int, dias_mes: int, corte: int | None) -> int`
  - `dias_suspension_de_fechas(emitido: date, vencimiento: date | None, diapago: int | None, corte: int | None) -> int`
  - `periodo_de_pago(dias_pago: int, dias_susp: int) -> PeriodoPago`
  - `dias_mora(dias_pago: int, dias_susp: int) -> int`
- `PeriodoClasificador.clasificar(estado_factura: str, fecha_pago: date | datetime | None, fecha_emision: date, dias_susp: int, hoy: date | None = None) -> PeriodoPago`
- `Poblacion(str, Enum)` con `ESTANDAR = "estandar"`, `CON_GRACIA = "con_gracia"` y `TODOS = "todos"`, y además:
  - `@classmethod resolver(cls, poblacion: "Poblacion | None", solo_estandar: bool | None) -> "Poblacion"`
  - `@property exige_plantilla_estandar -> bool`
  - `@property excluye_promesas -> bool`

- [ ] **Paso 1: Pruebas que fallan** en `test_reglas_pago.py`. Sustituyen a las de `periodo_por_dias`.

```python
from datetime import date
from futuisp_analytics.domain.services import reglas_pago as R
from futuisp_analytics.domain.value_objects.periodo_pago import PeriodoPago as P

def test_estandar_mismos_periodos_que_antes():
    s = R.dias_suspension(1, 2, 1, 31, 15)          # emite día 1, vence día 2, corte 15
    assert s == 16
    assert [R.periodo_de_pago(d, s) for d in (-3, 9, 10, 15, 16, 17, 30, 31)] == \
        [P.OPTIMO, P.OPTIMO, P.ACEPTABLE, P.ACEPTABLE, P.ACEPTABLE, P.CRITICO, P.CRITICO, P.PENDIENTE]

def test_gracia_especial_usa_su_suspension():
    s = R.dias_suspension(2, 3, 1, 31, 23)          # vence día 3, se suspende el 26
    assert s == 25
    assert R.periodo_de_pago(25, s) == P.ACEPTABLE  # pagó el día 26 (su día de suspensión)
    assert R.periodo_de_pago(26, s) == P.CRITICO    # pagó el día 27
    assert R.periodo_de_pago(39, s) == P.CRITICO
    assert R.periodo_de_pago(40, s) == P.PENDIENTE

def test_optimo_acotado_por_suspension():
    s = R.dias_suspension(0, 1, 1, 31, 5)           # suspensión al día 5
    assert R.periodo_de_pago(5, s) == P.OPTIMO
    assert R.periodo_de_pago(6, s) == P.CRITICO

def test_vencimiento_invalido_usa_diapago():
    for dif in (None, -13, 32):
        assert R.desfase_vencimiento(dif, 3, 1, 31) == 2
    assert R.desfase_vencimiento(None, 31, 1, 28) == 27   # febrero: acota a fin de mes
    assert R.desfase_vencimiento(None, 2, 15, 31) == 0    # cae antes de la emisión
    assert R.desfase_vencimiento(None, None, 1, 31) == 1  # diapago nulo → 2
    assert R.desfase_vencimiento(None, 0, 1, 31) == 1     # diapago 0 → 2
    assert R.desfase_vencimiento(0, 3, 1, 31) == 0 and R.desfase_vencimiento(31, 3, 1, 31) == 31

def test_corte_nulo_es_15():
    assert R.dias_suspension(1, 2, 1, 31, None) == 16

def test_de_fechas():
    assert R.dias_suspension_de_fechas(date(2026, 2, 1), None, 31, 15) == 27 + 15
    assert R.dias_suspension_de_fechas(date(2026, 12, 1), date(2026, 12, 3), 3, 23) == 25

def test_mora():
    assert R.dias_mora(16, 16) == 0 and R.dias_mora(17, 16) == 1 and R.dias_mora(20, 16) == 4
```

Se conservan las pruebas de `score_centesimas` y `puntos_ponderados`.

- [ ] **Paso 2: Pruebas que fallan** en `test_periodo_clasificador.py`.
  - Se adaptan las existentes con `dias_susp=16` (`_c` pasa 16 en vez de `CORTE`). Esperados: 12-10 ÓPTIMO, 12-11 ACEPTABLE, 12-17 ACEPTABLE, 12-18 CRÍTICO, 12-31 CRÍTICO y 2027-01-01 PENDIENTE. Sin pago: EN_PLAZO con `hoy=12-17` y PENDIENTE con `hoy=12-18`.
  - Se añade `test_gracia_especial_en_plazo`: `clasificar("No pagado", None, date(2026,12,1), 25, hoy=date(2026,12,26)) == EN_PLAZO`, y con `hoy=date(2026,12,27)` da `PENDIENTE`.

- [ ] **Paso 3: Pruebas que fallan** en `test_poblacion.py`.

```python
from futuisp_analytics.domain.value_objects.poblacion import Poblacion as Pb

def test_resolver():
    assert Pb.resolver(None, None) is Pb.CON_GRACIA
    assert Pb.resolver(None, True) is Pb.ESTANDAR
    assert Pb.resolver(None, False) is Pb.TODOS
    assert Pb.resolver(Pb.TODOS, True) is Pb.TODOS

def test_propiedades():
    assert Pb.ESTANDAR.exige_plantilla_estandar and not Pb.CON_GRACIA.exige_plantilla_estandar
    assert Pb.ESTANDAR.excluye_promesas and Pb.CON_GRACIA.excluye_promesas
    assert not Pb.TODOS.excluye_promesas
```

- [ ] **Paso 4: Ejecutar y confirmar el fallo.** `.venv/bin/pytest -q tests/unit/domain` debe fallar por importación o atributo inexistente.
- [ ] **Paso 5: Implementar** las interfaces de arriba.
  - `clasificar` normaliza `datetime` a `date`.
  - Para EN_PLAZO, `(hoy − fecha_emision).days <= dias_susp`.
  - Para el período, `periodo_de_pago((fp − emisión).days, dias_susp)`.
  - Docstrings en español con la tabla de períodos del spec.
  - Actualizar las descripciones de `PeriodoPago` en `domain/value_objects/periodo_pago.py`: "Pago antes de su suspensión", "Pago tras la suspensión (hasta 14 días)".
- [ ] **Paso 6:** `.venv/bin/pytest -q -W error tests/unit/domain` en verde.
- [ ] **Paso 7: Suite completa en verde.** Ejecutar `.venv/bin/pytest -q -W error`. El repositorio de facturas sigue pasando `corteautomatico` en la posición de `dias_susp` hasta la tarea 4. No rompe ninguna prueba, pero hay que anotarlo en el reporte.
- [ ] **Paso 8: Commit** `feat(dominio): período de pago por fecha de suspensión real y población`.

---

### Tarea 2: SQL de la regla y filtro de población

**Archivos:**
- Modificar: `src/futuisp_analytics/infrastructure/database/sql_periodo.py`
- Modificar: `src/futuisp_analytics/infrastructure/database/filtro_cliente_estandar.py`
- Pruebas:
  - `tests/unit/infrastructure/test_sql_periodo.py`
  - `tests/unit/infrastructure/test_filtro_cliente_estandar.py`

**Interfaces que consume:** de la tarea 1, `reglas_pago.*` y `Poblacion`.

**Interfaces que produce:**
- `sql_dias_suspension(dif_venc: str, diapago: str, dia_emision: str, dias_mes: str, corte: str) -> str`: expresión entera que replica `reglas_pago.dias_suspension`. Usa solo `CASE`, `COALESCE`, `MIN`/`MAX` de dos argumentos mediante `CASE` y aritmética, para que corra igual en sqlite y MariaDB.
- `sql_periodo(dias_pago: str, dias_susp: str, pagado: str) -> str`: CASE con `'OPTIMO' | 'ACEPTABLE' | 'CRITICO' | 'PENDIENTE'`.
- `sql_dias_mora(dias_pago: str, dias_susp: str, pagado: str) -> str`
- `SQL_DIF_VENC = "DATEDIFF(f.vencimiento, f.emitido)"`, `SQL_DIA_EMISION = "DAY(f.emitido)"` y `SQL_DIAS_MES = "DAY(LAST_DAY(f.emitido))"`: constantes MariaDB. Las pruebas usan columnas sqlite en su lugar.
- `filtro_poblacion_sql(poblacion: Poblacion, alias_usuario: str = "u", alias_aviso: str = "a") -> str | None`: `None` para `TODOS`.
- `condicion_poblacion_orm(poblacion: Poblacion) -> ColumnElement[bool] | None`
- Se mantiene `sql_corte` solo si alguien lo usa tras la tarea 3. Si no, se elimina en la tarea 3.

- [ ] **Paso 1: Pruebas que fallan.** Paridad con sqlite, como la existente.

```python
def test_paridad_suspension():
    con = sqlite3.connect(":memory:")
    expr = sql_dias_suspension("dv", "dp", "de", "dm", "c")
    for dv, dp, de, dm, c in itertools.product(
        [None, -13, 0, 1, 2, 31, 32], [None, 0, 2, 3, 10, 31], [1, 15], [28, 31], [None, 7, 15, 23]
    ):
        (sql,) = con.execute(f"SELECT {expr} FROM (SELECT ? dv, ? dp, ? de, ? dm, ? c)",
                             (dv, dp, de, dm, c)).fetchone()
        assert sql == R.dias_suspension(dv, dp, de, dm, c), (dv, dp, de, dm, c)

def test_paridad_periodo_y_mora():
    con = sqlite3.connect(":memory:")
    per, mora = sql_periodo("d", "s", "1"), sql_dias_mora("d", "s", "1")
    for d, s in itertools.product(range(-5, 45), [5, 16, 18, 25, 29]):
        (p, m) = con.execute(f"SELECT {per}, {mora} FROM (SELECT ? d, ? s)", (d, s)).fetchone()
        assert p == R.periodo_de_pago(d, s).value and m == R.dias_mora(d, s), (d, s)

def test_sin_pago_es_pendiente_y_sin_mora():
    con = sqlite3.connect(":memory:")
    assert con.execute(f"SELECT {sql_periodo('NULL', '16', '0')}").fetchone() == ("PENDIENTE",)
    assert con.execute(f"SELECT {sql_dias_mora('NULL', '16', '0')}").fetchone() == (0,)
```

Filtro:

```python
def test_filtro_poblacion_sql():
    est = filtro_poblacion_sql(Poblacion.ESTANDAR, "u", "av")
    assert "av.diapago = 2" in est and "av.corteautomatico = 15" in est and "credito" in est
    gra = filtro_poblacion_sql(Poblacion.CON_GRACIA, "u", "av")
    assert "credito" in gra and "diapago" not in gra
    assert filtro_poblacion_sql(Poblacion.TODOS) is None
```

Más una prueba ORM análoga: la compilación de `condicion_poblacion_orm(CON_GRACIA)` contiene `credito` y no contiene `diapago`, y `TODOS` devuelve `None`.

- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.**
  - Se eliminan `periodo_por_dias` y `DIA_LIMITE_CRITICO` de `reglas_pago`, y también la prueba vieja de paridad que los usaba.
  - Las funciones viejas `filtro_estandar_sql` y `condicion_estandar_orm` pasan a ser envoltorios de `ESTANDAR` hasta que las tareas 3 y 4 migren a sus llamadores. La tarea 4 las elimina.
  - Las constantes salen del dominio: `int(...)` de las constantes de `reglas_pago` y `PoliticaClienteEstandar`, nunca literales sueltos.
- [ ] **Paso 4:** `.venv/bin/pytest -q -W error tests/unit/infrastructure/test_sql_periodo.py tests/unit/infrastructure/test_filtro_cliente_estandar.py` en verde.
- [ ] **Paso 5: Commit** `feat(sql): suspensión real y población en SQL con paridad probada`.

---

### Tarea 3: Ranking global y estadísticas

**Archivos:**
- Modificar: `src/futuisp_analytics/infrastructure/database/queries/ranking.py`
- Modificar: `src/futuisp_analytics/infrastructure/database/repositories/ranking_repository_impl.py`
- Modificar: `src/futuisp_analytics/application/ports/ranking_repository.py`
- Modificar: `src/futuisp_analytics/application/use_cases/obtener_ranking_global.py`
- Pruebas:
  - `tests/unit/infrastructure/test_ranking_query.py`
  - `tests/unit/infrastructure/test_ranking_repository.py`
  - `tests/unit/application/test_ranking_snapshot.py`

**Interfaces que consume:** de las tareas 1 y 2, `Poblacion`, `sql_dias_suspension`, `sql_periodo`, `sql_dias_mora`, `filtro_poblacion_sql` y las constantes `SQL_*`.

**Interfaces que produce:**
- `construir_query_ranking(buscar: str | None, poblacion: Poblacion) -> tuple[str, dict]`
- `RankingRepository.obtener_contadores(buscar: str | None, poblacion: Poblacion, umbral: int) -> pl.DataFrame`
- `clave_snapshot(buscar: str | None, poblacion: Poblacion) -> str`: devuelve `f"ranking:snapshot:{parte}:pob:{poblacion.value}"`, con `parte` igual que hoy.
- `ObtenerRankingGlobal.snapshot(buscar, poblacion)`
- `ObtenerRankingGlobal.execute(..., poblacion: Poblacion = Poblacion.CON_GRACIA)`
- `ObtenerRankingGlobal.estadisticas(poblacion: Poblacion)`
- Las respuestas llevan `"poblacion": poblacion.value` y `"solo_estandar": poblacion is Poblacion.ESTANDAR`.

- [ ] **Paso 1: Pruebas que fallan.**
  - **Filtro por población:** `construir_query_ranking(None, Poblacion.ESTANDAR)` contiene `filtro_poblacion_sql(ESTANDAR, "u", "av")`. Con `CON_GRACIA` contiene `NOT EXISTS (SELECT 1 FROM credito` y no `av.diapago = 2`. Con `TODOS` no contiene `credito`.
  - **Columnas leídas:** el SQL contiene `f.vencimiento`, `av.diapago` y `DATEDIFF(op.fecha_pago, f.emitido)`.
  - **EN_PLAZO:** se excluye con `DATEDIFF(CURDATE(), f.emitido) <= (` seguido de la expresión de suspensión, y solo si no está pagado (se adapta la prueba existente `test_en_plazo_excluye_solo_si_no_pagado`).
  - **Mora:** `dias_mora_promedio` usa `sql_dias_mora`.
  - **Caché:** `clave_snapshot(None, Poblacion.CON_GRACIA) == "ranking:snapshot:todos:pob:con_gracia"` (verificar que `parte` vale `"todos"` cuando `buscar` es None; ajustar al formato actual) y las claves de dos poblaciones difieren.
  - Se adaptan las pruebas existentes que pasan `True`/`False`.
- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.**
  - La subconsulta expone `dias` (`DATEDIFF(op.fecha_pago, f.emitido)`) y `susp` (`sql_dias_suspension(SQL_DIF_VENC, "av.diapago", SQL_DIA_EMISION, SQL_DIAS_MES, "av.corteautomatico")`). Se usan en `sql_periodo` y `sql_dias_mora`.
  - Se elimina la columna `corte`, salvo que otra cosa la lea.
  - `sql_corte` se elimina si ya no tiene usos.
- [ ] **Paso 4:** pruebas de ranking en verde.
- [ ] **Paso 5: Commit** `feat(ranking): suspensión real por factura y parámetro de población`.

---

### Tarea 4: Métricas del mes, análisis anual, historial y top

**Archivos:**
- Modificar: `src/futuisp_analytics/infrastructure/database/repositories/factura_repository_impl.py`
- Modificar: `src/futuisp_analytics/application/ports/factura_repository.py`
- Modificar los casos de uso:
  - `application/use_cases/obtener_metricas_mes.py`
  - `application/use_cases/obtener_analisis_anual.py`
  - `application/use_cases/obtener_historial_usuario.py`
- Modificar: `src/futuisp_analytics/infrastructure/database/filtro_cliente_estandar.py` (eliminar los envoltorios viejos)
- Pruebas:
  - `tests/unit/application/test_obtener_historial_usuario.py`
  - nueva `tests/unit/infrastructure/test_factura_repository_clasificacion.py`

**Interfaces que consume:** de la tarea 1, `dias_suspension_de_fechas`, `PeriodoClasificador.clasificar(..., dias_susp, ...)` y `Poblacion`; de la tarea 2, `condicion_poblacion_orm`.

**Interfaces que produce:**
- Los cuatro métodos del puerto `FacturaRepository` y los tres casos de uso cambian `solo_estandar: bool = True` por `poblacion: Poblacion = Poblacion.CON_GRACIA`.
- Helper privado en el repositorio: `_analisis_de_fila(row) -> AnalisisPago`. Elimina el bloque duplicado entre `obtener_analisis_mes` y `obtener_analisis_usuario`.
- `AnalisisPago.fecha_corte_real` pasa a ser `emitido + timedelta(days=dias_susp)`, es decir, la fecha de suspensión real.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_factura_repository_clasificacion.py`** prueba `_analisis_de_fila` con un objeto fila falso (`SimpleNamespace`) con `emitido`, `vencimiento`, `diapago`, `corteautomatico`, `fecha_primer_pago` (datetime con hora), `estado`, etc.:
    - estándar pagado el 2026-12-17 10:30 → `ACEPTABLE` y `fecha_corte_real == date(2026,12,17)`; pagado el 2026-12-18 → `CRITICO`;
    - vence el día 3 con corte 23, pagado el 2026-12-26 → `ACEPTABLE`, pagado el 2026-12-27 → `CRITICO` y `fecha_corte_real == date(2026,12,26)`;
    - `vencimiento=None` y `diapago=3` → se usa el respaldo.
  - **`test_obtener_historial_usuario.py`:** el mensaje 404 contiene `"Use poblacion=todos para verlo."` cuando la población no es `TODOS`, y el caso de uso acepta `poblacion=`.
- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.**
  - Las consultas seleccionan además `Factura.vencimiento` y `TblAvisoUser.diapago`.
  - El filtro de población se aplica con `condicion_poblacion_orm(poblacion)` (`None` = sin filtro).
  - `obtener_top_usuarios` mantiene su lógica.
  - Se eliminan `filtro_estandar_sql` y `condicion_estandar_orm` si ya no tienen usos (`grep`).
- [ ] **Paso 4:** `.venv/bin/pytest -q -W error tests/unit/application tests/unit/infrastructure tests/unit/domain` en verde.
- [ ] **Paso 5: Commit** `feat(facturas): métricas, historial y top con suspensión real y población`.

---

### Tarea 5: Endpoints de analytics con `poblacion`

**Archivos:**
- Modificar: `src/futuisp_analytics/interfaces/api/v1/endpoints/analytics.py`
- Modificar: `src/futuisp_analytics/interfaces/api/v1/schemas/analytics.py` (descripciones de los períodos)
- Pruebas:
  - `tests/unit/interfaces/test_analytics_endpoints.py`
  - `tests/unit/interfaces/test_cache_keys.py`

**Interfaces que consume:** `Poblacion.resolver` y los casos de uso de las tareas 3 y 4 con `poblacion=`.

**Interfaces que produce:**
- `cache_key(prefijo: str, *partes, poblacion: Poblacion) -> str`: termina en `:pob:<valor>`.
- Los siete endpoints (`payment-behavior`, `user/{id}/history`, `annual-analysis/{año}`, `top-users`, `global-ranking`, `global-stats`) reciben:
  - `poblacion: Poblacion | None = Query(None, description=...)`;
  - `solo_estandar: bool | None = Query(None, deprecated=True, description=...)`;
  - y resuelven con `Poblacion.resolver`.

- [ ] **Paso 1: Pruebas que fallan**, con el patrón de cliente y dependencias falsas ya usado en `test_analytics_endpoints.py`:
  - **Por defecto:** `GET /analytics/global-ranking` sin parámetros llama al caso de uso con `Poblacion.CON_GRACIA`.
  - **Alias:** `?solo_estandar=true` lo llama con `ESTANDAR`.
  - **Precedencia:** `?poblacion=todos&solo_estandar=true` lo llama con `TODOS`.
  - **Valor inválido:** `?poblacion=xx` responde 422.
  - **Top:** `top-users` responde con `"poblacion"` y `"solo_estandar"`.
  - **Caché:** `cache_key("metricas", "a", poblacion=Poblacion.TODOS) == "metricas:a:pob:todos"`.
- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.**
  - Las descripciones de los períodos en las docstrings y los esquemas dicen:
    - "OPTIMO: pagó en los primeros 10 días y antes de su suspensión";
    - "OPTIMO: pagó del día de emisión al día 10, o por adelantado";
    - "ACEPTABLE: pagó del día 11 hasta su fecha de suspensión (vencimiento + días de gracia del cliente)";
    - "CRITICO: pagó después de su suspensión (hasta 14 días)".
  - `SOLO_ESTANDAR_DESC` pasa a "Obsoleto: use `poblacion`".
- [ ] **Paso 4:** `.venv/bin/pytest -q -W error tests/unit/interfaces` en verde.
- [ ] **Paso 5: Commit** `feat(api): parámetro poblacion en analytics (solo_estandar como alias)`.

---

### Tarea 6: Churn — hechos con vencimiento y variables por suspensión

**Archivos:**
- Modificar: `src/futuisp_analytics/infrastructure/ml/hechos_churn.py` (extraer `vencimiento`)
- Modificar: `src/futuisp_analytics/application/churn/hechos.py` (docstring del esquema)
- Crear: `src/futuisp_analytics/application/churn/suspension.py`
- Modificar: `src/futuisp_analytics/application/churn/variables.py`
- Modificar: `src/futuisp_analytics/application/churn/calidad.py` (conteo de respaldos)
- Modificar: `tests/unit/conftest.py` (el dataset sintético lleva `vencimiento`)
- Pruebas:
  - nueva `tests/unit/application/churn/test_suspension.py`
  - `test_variables.py`, `test_calidad.py`
  - `tests/unit/infrastructure/test_hechos_churn.py`

**Interfaces que consume:** `reglas_pago.dias_suspension` y sus constantes (tarea 1).

**Interfaces que produce:**
- `expr_dias_suspension() -> pl.Expr`: devuelve `dias_susp` (Int64) a partir de las columnas `emitido`, `vencimiento`, `diapago` y `corteautomatico`.
- `expr_respaldo_vencimiento() -> pl.Expr`: booleano, verdadero cuando el vencimiento no es válido.
- `HechosChurn.facturas` añade `vencimiento: Date` (null permitido).
- `depurar` añade el conteo `"vencimientos_respaldo"`, que solo cuenta y no excluye.

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_suspension.py`:** paridad con el dominio. Se arma un DataFrame con el producto cartesiano de:
    - `emitido` ∈ {2026-02-01, 2026-12-01, 2026-12-15};
    - `vencimiento` ∈ {None, emitido−13, emitido, emitido+1, emitido+2, emitido+31, emitido+32};
    - `diapago` ∈ {None, 0, 2, 3, 31};
    - `corte` ∈ {None, 7, 15, 23}.

    Para cada fila, `expr_dias_suspension()` == `R.dias_suspension_de_fechas(...)`.
  - **`test_variables.py`:**
    - Estándar con una factura emitida el 12-01, vencimiento 12-02 y sin pago: en `T=2026-12-17`, `facturas_vencidas == 0`; en `T=2026-12-18`, `== 1`.
    - Cliente con `diapago=3`, `corte=23` y vencimiento 12-03, sin pago: en `T=2026-12-26`, `facturas_vencidas == 0`; en `T=2026-12-27`, `== 1`.
    - Pago tardío: el mismo cliente pagado el 12-26 no cuenta en `pagos_tardios_3m`; pagado el 12-27 sí cuenta.
  - **`test_calidad.py`:** `depurar` informa `vencimientos_respaldo` (2 con dos facturas de vencimiento nulo).
  - **`test_hechos_churn.py`:** el SQL de facturas incluye `CAST(f.vencimiento AS CHAR) AS vencimiento` y el esquema resultante tiene `vencimiento: Date`.
- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.**
  - **`_facturas_a_t`:** une `diapago` y `corteautomatico` del cliente y calcula `susp`.
    - `vencida = ~pagado & (edad > susp)`
    - `tardio = pagado & (dias > susp)`
    - `puntual = pagado & (dias < DIAS_OPTIMO) & (dias <= susp)`
  - Se elimina la columna `corte` si ya no tiene uso.
  - Las variables y su orden en `VARIABLES` no cambian.
  - **Fixture `dataset_sintetico`:** genera `vencimiento = emitido + 1 día` y mantiene sus propiedades. Las pruebas de entrenamiento existentes deben seguir en verde.
- [ ] **Paso 4:** `.venv/bin/pytest -q -W error tests/unit/application/churn tests/unit/infrastructure/test_hechos_churn.py` en verde.
- [ ] **Paso 5: Commit** `feat(churn): variables por fecha de suspensión real`.

---

### Tarea 7: Churn — población, jobs, metadata, CLI y API de ML

**Archivos:**
- Modificar en `src/futuisp_analytics/application/churn/`:
  - `dataset.py`
  - `jobs.py`
  - `consultas.py`
- Modificar: `src/futuisp_analytics/infrastructure/ml/almacen_churn.py`
- Modificar: `src/futuisp_analytics/cli/churn.py`
- Modificar en `src/futuisp_analytics/interfaces/api/v1/`:
  - `endpoints/ml.py`
  - `schemas/ml.py`
- Modificar: `docs/churn-jobs.md`
- Pruebas: `test_dataset.py`, `test_jobs.py`, `tests/unit/cli/test_churn_cli.py`, `tests/unit/infrastructure/test_almacen_churn.py` y `tests/unit/interfaces/test_ml_endpoints.py`

**Interfaces que consume:** `Poblacion` (tarea 1) y las variables de la tarea 6.

**Interfaces que produce:**
- `foto(hechos, T, poblacion: Poblacion, con_credito: bool = False)`
- `construir_dataset(hechos, fotos, poblacion: Poblacion = Poblacion.CON_GRACIA)`. El entrenamiento **no** filtra por `credito`.
- `foto_actual(hechos, T, poblacion: Poblacion = Poblacion.CON_GRACIA)`. Excluye `credito` si `poblacion.excluye_promesas`.
- `jobs.entrenar(fuente, almacen, hoy, poblacion: Poblacion = Poblacion.CON_GRACIA, ...)` y `jobs.puntuar(fuente, almacen, hoy, poblacion: Poblacion | None = None)`.
- `jobs.poblacion_de_metadata(meta: dict) -> Poblacion`: usa `meta["poblacion"]` si existe; si no, `solo_estandar` (`True` pasa a `ESTANDAR` y `False` a `TODOS`); si no hay ninguno, `ESTANDAR`.
- `AlmacenModelos.guardar_modelo(..., poblacion: Poblacion)`: la metadata guarda `"poblacion": valor` y `"solo_estandar": poblacion is ESTANDAR`.
- CLI:
  - `--poblacion {estandar,con_gracia,todos}`, por defecto `con_gracia`;
  - `--todos` se mantiene como alias de `todos`;
  - `--poblacion` gana si llegan ambos.
- `InfoModelo` (esquema) añade `poblacion: str | None`. `consultas` la rellena con `poblacion_de_metadata(meta).value`.
- El batch de ML acepta `poblacion` y `solo_estandar` como ignorados, con la descripción actual.
- `DETALLE_FUERA_DE_POBLACION` dice "(fuera de la población del modelo, con promesa de pago, <3 meses, sin facturación en 45 días o retirado)".

- [ ] **Paso 1: Pruebas que fallan.**
  - **`test_dataset.py`:** con hechos de dos clientes (uno estándar y otro con `diapago=3` y `corte=23`, ambos sin crédito), en `foto_actual`:
    - `CON_GRACIA` incluye a ambos;
    - `ESTANDAR` solo al estándar;
    - un tercer cliente con `credito=1` entra solo con `TODOS`.
    - En `construir_dataset`, el de `credito=1` sí entra con `CON_GRACIA`.
  - **`test_jobs.py`:**
    - `poblacion_de_metadata({"solo_estandar": True}) is ESTANDAR`;
    - `({"poblacion": "con_gracia", "solo_estandar": False}) is CON_GRACIA`;
    - `({}) is ESTANDAR`;
    - `entrenar` guarda `poblacion` en la metadata;
    - `puntuar` usa la del modelo y avisa si difiere.
  - **`test_churn_cli.py`:** sin flags se pasa `CON_GRACIA`, `--todos` pasa `TODOS` y `--poblacion estandar` pasa `ESTANDAR`.
  - **`test_almacen_churn.py`:** la metadata trae `poblacion` y `solo_estandar` coherentes.
  - **`test_ml_endpoints.py`:** `model/info` expone `poblacion`.
- [ ] **Paso 2:** confirmar que fallan.
- [ ] **Paso 3: Implementar.** Actualizar `docs/churn-jobs.md`: la opción `--poblacion`, el valor por defecto `con_gracia` y la nota de que el primer `entrenar` tras desplegar estrena la regla nueva.
- [ ] **Paso 4:** suite completa `.venv/bin/pytest -q -W error` en verde.
- [ ] **Paso 5: Commit** `feat(churn): población con gracia especial por defecto en dataset, jobs, CLI y API`.

---

## Verificación final (controlador, datos reales en solo lectura, antes de desplegar)

1. **Ranking estándar:** se comparan los contadores por período, viejo (imagen actual) frente a nuevo. Simulación con la regla final: unas 6.456 facturas de 51.635 cambian (ÓPTIMO → ACEPTABLE 4.364, pagadas el día 11; CRÍTICO → ACEPTABLE 2.086, pagadas el día de la suspensión). Se aceptan ±10 %.
2. **Ranking `con_gracia`:** entre 150 y 250 clientes más que `estandar`.
3. **Tiempos:** el ranking en frío no debe empeorar más del 20 % frente a la medida actual.
4. **Churn:** `entrenar --poblacion con_gracia` en una carpeta temporal. Se comparan las métricas con el modelo actual y se anotan en `docs/superpowers/specs/2026-12-17-churn-antes-despues.md`, en una sección nueva "Regla de suspensión real".
5. **Despliegue** (con aprobación del usuario): `build` → `scripts/churn_job.sh entrenar` → `up -d api` → comprobar endpoints.
