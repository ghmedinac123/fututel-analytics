# Churn temporal — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sustituir el modelo de churn actual por uno nuevo con estas propiedades:
- Predice el retiro en los próximos 60 días.
- Se entrena con un dataset point-in-time depurado y auditable.
- Se valida en el tiempo y solo se promueve si supera una línea base.
- Corre como job con CPU y RAM limitadas, y la API solo sirve predicciones precalculadas.

**Architecture:** el flujo tiene cuatro piezas, y la misma función de variables sirve para entrenar y para predecir.
1. `infrastructure/ml/hechos_churn.py` extrae los hechos brutos (3 consultas de solo lectura, con fechas normalizadas).
2. `application/churn/*` hace todo en Polars, sklearn y XGBoost, sin FastAPI ni SQLAlchemy: depuración, variables por foto, población y etiqueta, evaluación, línea base, entrenamiento, calibración y explicaciones.
3. `infrastructure/ml/almacen_churn.py` guarda modelo, metadata, dataset y predicciones en el volumen `models/`.
4. `cli/churn.py` ejecuta los jobs `entrenar` y `puntuar` en un servicio de compose con límites. Los endpoints de `ml.py` solo leen.

**Tech Stack:** Python 3.12, Polars (parquet nativo, sin pyarrow), XGBoost, scikit-learn (LogisticRegression para calibración Platt, métricas), SHAP, Optuna (opcional), FastAPI, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-17-churn-temporal-design.md`. Lo de ONU queda fuera; ver `2026-12-17-churn-onu-pendiente.md`.

## Global Constraints

- **BD MikroWisp de solo lectura.** Nunca se escribe en ella y los tests no la usan.
- **Capas:**
  - `application/churn` no importa `fastapi`, `sqlalchemy` ni `infrastructure`.
  - `domain` sigue puro.
  - Se reutilizan `reglas_pago.corte_efectivo`, `DIA_OPTIMO_MAX` y `PoliticaClienteEstandar.DIA_PAGO/DIAS_CORTE`.
- **Sin fuga.** Una variable en la foto `T` usa solo facturas con `emitido < T`, pagos con `fp < T` y tickets con fecha `< T`. Nunca se usan estado actual, `credito`, `fecha_suspendido`, `mora` ni `reconexion` como variables.
- **Etiqueta y fotos.**
  - Etiqueta: `y = fr ∈ [T, T+60 días)`, donde `fr` = `fecha_retirado` solo si el estado actual es `RETIRADO`; si no, `fr = null`.
  - Fotos: el día 1 de cada mes desde 2024-07-01 hasta el último `T` con `T + 60 ≤ hoy`.
- **Población en T:**
  - una factura emitida en `[T-45, T)`;
  - `fr` null o `fr ≥ T`;
  - `antiguedad_meses ≥ 3`;
  - con `solo_estandar` (por defecto True): `diapago == 2` y `corteautomatico == 15`.
  - En la foto de predicción (hoy) además `credito == 0`.
- **Tramos temporales.** Con las fotos ordenadas: prueba = las últimas 4; hueco = las 2 anteriores; calibración = las 3 anteriores; entrenamiento = el resto, mínimo 6.
- **Puerta de promoción** (decidida por el usuario el 2026-12-17, opción 1). Se promueve si `positivos_test ≥ 60`, `pr_auc ≥ baseline.pr_auc`, `lift_decil ≥ baseline.lift_decil` y `precision@100 ≥ baseline.precision@100 − 0.01` (tolerancia de 1 cliente por cada 100).
- **Niveles de riesgo.** Con `base` = tasa de positivos del tramo de calibración, y `p` como probabilidad 0–1:
  - "CRÍTICO" si `p ≥ 5·base`;
  - "ALTO" si `p ≥ 3·base`;
  - "MEDIO" si `p ≥ 1.5·base`;
  - "BAJO" en el resto.
- **Recursos.**
  - Job: `cpus: "2"`, `mem_limit: 3g`, `OMP_NUM_THREADS=2`, `POLARS_MAX_THREADS=2` y XGBoost con `n_jobs=2`.
  - API: `cpus: "2"`, `mem_limit: 1536m`.
- **API.**
  - Se conservan los campos de `PrediccionUsuario`, `UsuarioEnRiesgo`, `ResultadoBatch`, `MetricasModelo`, `DatasetInfo` y `ModeloActual`. Solo se añaden campos opcionales.
  - `POST /ml/train/churn` responde 410.
  - Sin predicciones, los endpoints de predicción responden 503.
  - Un cliente sin predicción recibe 404.
- **Tests y commits.**
  - Tests: `.venv/bin/pytest -q`. Al empezar pasan 99; tras quitar los tests del código viejo, todos deben seguir pasando y sin advertencias.
  - Cada commit termina con `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Fuga temporal.** Añadir hechos con fecha ≥ T no debe cambiar ninguna variable de la foto T. El test de la Task 3 lo fija.
2. **Fechas basura.** Valores `0000-00-00`, `None` o con hora mezclada se convierten en null sin romper nada. Tests en la Task 1.
3. **Reactivado.** Un cliente ACTIVO con `fecha_retirado` vieja nunca es positivo y se cuenta en el reporte. Test en la Task 2.
4. **Dataset degenerado.** Pocas filas, cero positivos o tasa fuera de rango deben dar `DatasetInvalido`, no un modelo. Tests en las Tasks 2 y 6.
5. **API sin predicciones o con cliente fuera de la población.** Debe responder 503 o 404 con mensaje claro, no 500. Tests en la Task 9.

---

### Task 1: Hechos brutos con fechas normalizadas

**Files:**
- Create: `src/futuisp_analytics/application/churn/__init__.py`
- Create: `src/futuisp_analytics/application/churn/hechos.py`, con el dataclass `HechosChurn` y el puerto `FuenteHechosChurn(Protocol)`.
- Create: `src/futuisp_analytics/infrastructure/ml/hechos_churn.py`, con `ExtractorHechosChurn`.
- Test: `tests/unit/infrastructure/test_hechos_churn.py`

**Interfaces:**
- Produces:
  - `HechosChurn(facturas: pl.DataFrame, clientes: pl.DataFrame, soporte: pl.DataFrame)`, un dataclass congelado con estos esquemas:
    - `facturas`: `idcliente Int64, emitido Date, total Float64, fp Date (null = sin pago)`.
    - `clientes`: `id Int64, estado Utf8, fr Date (ya aplicada la regla de reactivado: null si estado != RETIRADO), fecha_retirado_cruda Date, diapago Int64, corteautomatico Int64, zona Int64, credito Int8`.
    - `soporte`: `idcliente Int64, fecha Date`.
  - `FuenteHechosChurn` con `async extraer() -> HechosChurn` y `async contactos(ids: list[int]) -> pl.DataFrame`. Este último devuelve `id, nombre, telefono, correo, direccion`, con el teléfono como móvil y, si no hay, teléfono. Los vacíos se rellenan con "Sin teléfono", "Sin correo" y "Sin dirección".
  - `fecha_segura(col: str) -> pl.Expr`: convierte texto `YYYY-MM-DD[...]` a Date, y `0000-00-00` o inválido a null.
- SQL:
  - Las fechas salen con `CAST(x AS CHAR)`.
  - Facturas: `estado <> 'Anulado' AND total > 0`, con `fp = MIN(operaciones.fecha_pago) WHERE cobrado > 0`, igual que la subconsulta de `queries/ranking.py`.
  - Contactos: `WHERE id IN :ids` con `bindparam(expanding=True)`.
  - Usar `resultado_a_dataframe`.

- [ ] **Step 1: Escribir los tests que fallan** con una sesión falsa que devuelva filas crudas:
  - `test_fechas_basura_a_null`: `"0000-00-00"`, `None`, `"2026-01-05 10:00:00"` y `"basura"` dan `[null, null, 2026-01-05, null]`.
  - `test_reactivado_sin_fr`: estado ACTIVO con `fecha_retirado` `"2025-03-01"` da `fr` null y `fecha_retirado_cruda` 2025-03-01.
  - `test_retirado_con_fecha`: RETIRADO con `"2026-02-10"` da `fr` 2026-02-10.
  - `test_esquemas`: los dtypes son exactamente los de Interfaces.
  - `test_contactos_movil_preferente`.
- [ ] **Step 2:** Ejecutar `.venv/bin/pytest tests/unit/infrastructure/test_hechos_churn.py -q`. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: todo verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): extractor de hechos brutos con fechas normalizadas`.

### Task 2: Depuración y reporte de calidad

**Files:**
- Create: `src/futuisp_analytics/application/churn/calidad.py`
- Test: `tests/unit/application/churn/test_calidad.py`, con `__init__.py` en `tests/unit/application/churn/`.

**Interfaces:**
- Consumes: `HechosChurn`.
- Produces:
  - `class DatasetInvalido(Exception)`.
  - `depurar(hechos: HechosChurn) -> tuple[HechosChurn, dict[str, int]]`. Aplica estas reglas, cada una con su conteo en el dict y con estas claves exactas:
    - `"facturas_sin_fecha"`: facturas con `emitido` null; se descartan.
    - `"retirados_sin_fecha"`: clientes RETIRADO con `fr` null; se excluyen.
    - `"reactivados"`: clientes no RETIRADO con `fecha_retirado_cruda` no null; se conservan con `fr` null y solo se cuentan.
    - `"retirados_sin_facturas"`: se excluyen.
    - `"facturas_post_retiro"`: facturas con `emitido > fr + 45 días`; se descartan.
  - `validar(dataset: pl.DataFrame, min_filas: int = 50_000, tasa_min: float = 0.005, tasa_max: float = 0.15) -> dict`. Recibe un dataset con columnas `T` e `y` y devuelve `{"filas", "fotos", "positivos", "tasa", "positivos_por_foto": {iso: n}}`. Lanza `DatasetInvalido` con un mensaje claro si:
    - `filas < min_filas`;
    - la tasa está fuera de rango;
    - alguna foto tiene 0 positivos.

- [ ] **Step 1: Escribir los tests que fallan.** Un test por regla con hechos sintéticos mínimos, que verifique el conteo y el efecto. Además, para `validar`:
  - un caso válido;
  - pocas filas;
  - tasa alta;
  - una foto sin positivos. Los tres últimos deben lanzar `DatasetInvalido`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): depuración de datos y validación de calidad del dataset`.

### Task 3: Variables point-in-time

**Files:**
- Create: `src/futuisp_analytics/application/churn/variables.py`
- Test: `tests/unit/application/churn/test_variables.py`

**Interfaces:**
- Consumes: `HechosChurn`, `reglas_pago.corte_efectivo` y `DIA_OPTIMO_MAX`.
- Produces:
  - `VARIABLES: tuple[str, ...]`, en este orden exacto: `("facturas_vencidas", "deuda_vencida_ratio", "dias_sin_pago", "pagos_puntuales_3m", "pagos_puntuales_6m", "pagos_tardios_3m", "pagos_tardios_6m", "promedio_dias_pago_6m", "tendencia_dias_pago", "monto_promedio_6m", "ratio_ultimo_monto", "antiguedad_meses", "tickets_30d", "tickets_90d", "mes", "zona")`.
  - `construir_variables(hechos: HechosChurn, T: date) -> pl.DataFrame`. Devuelve una fila por cliente con al menos una factura `emitido < T`, con las columnas:
    - `usuario_id`;
    - todas las de `VARIABLES` (Float64; nulos permitidos donde se indica);
    - las auxiliares no-variable `ultima_emision`, `deuda_vencida`, `total_facturas` y `pct_puntual_6m`.
- Definiciones, con `pagado = fp no null y fp < T`, `dias = fp - emitido`, `corte = corte_efectivo(corteautomatico)` y ventanas Xm = `emitido ∈ [T - X·30 días, T)`:
  - `vencida`: `emitido ≤ T - (corte + 1) días` y no pagada.
  - `facturas_vencidas` = número de vencidas. `deuda_vencida` = suma de `total` de las vencidas.
  - `monto_promedio_6m` = media de `total` en 6 meses (null si no hay). `deuda_vencida_ratio` = `deuda_vencida / monto_promedio_6m` (0 si el monto es null o 0).
  - `dias_sin_pago` = `T - max(fp pagadas)` en días. Si nunca pagó, `T - primera emisión`.
  - `pagos_puntuales_Xm` = pagadas en la ventana con `dias ≤ DIA_OPTIMO_MAX`. `pagos_tardios_Xm` = pagadas en la ventana con `dias > corte`.
  - `promedio_dias_pago_6m` = media de `dias` de las pagadas en 6 meses (null si no hay).
  - `tendencia_dias_pago` = media de `dias` de las pagadas de `[T-90, T)` menos la media de `[T-180, T-90)` (null si falta alguna).
  - `ratio_ultimo_monto` = `total` de la última emisión `< T`, dividido por `monto_promedio_6m` (null si el monto es null).
  - `antiguedad_meses` = `(T - primera emisión).days / 30`.
  - `tickets_30d` y `tickets_90d` = tickets con fecha en `[T-30, T)` y `[T-90, T)`.
  - `mes` = `T.month`. `zona` del cliente.
  - `total_facturas` = facturas con `emitido < T`. `pct_puntual_6m` = `pagos_puntuales_6m / facturas en 6 meses · 100` (0 si no hay).

- [ ] **Step 1: Escribir los tests que fallan:**
  - `test_sin_fuga`: construir con hechos H, luego añadir facturas, pagos y tickets con fecha ≥ T, y también pagos en `fp ≥ T` de facturas viejas. Las variables deben ser idénticas, salvo que el pago posterior hace que esa factura siga contando como no pagada a T.
  - `test_vencida_respeta_corte`: corte 15, `emitido = T-16` da no vencida; `T-17` da vencida.
  - `test_ventanas`: casos manuales para puntuales y tardíos 3m/6m, promedio, tendencia y ratio del último monto.
  - `test_nunca_pago`.
  - `test_columnas_y_tipos`: comprueba las columnas y el orden de `VARIABLES`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar de forma vectorizada: un solo `group_by` sobre las facturas filtradas `< T`, sin bucles por cliente.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): variables point-in-time sin fuga`.

### Task 4: Población, etiqueta y fotos

**Files:**
- Create: `src/futuisp_analytics/application/churn/dataset.py`
- Test: `tests/unit/application/churn/test_dataset.py`

**Interfaces:**
- Consumes: `construir_variables`, `VARIABLES` y `HechosChurn` (ya depurados).
- Produces:
  - `HORIZONTE_DIAS = 60`.
  - `fotos_entrenables(hoy: date, inicio: date = date(2024, 7, 1)) -> list[date]`: días 1 de cada mes con `T + 60 ≤ hoy`.
  - `foto(hechos, T, solo_estandar: bool, con_credito: bool = False) -> pl.DataFrame`: variables más la población de las Global Constraints. Con `con_credito=True` exige además `credito == 0`, que es el modo predicción. Añade la columna `T`.
  - `construir_dataset(hechos, fotos: list[date], solo_estandar: bool = True) -> pl.DataFrame`: concatena `foto(...)` con `y` (Int8) para cada T.
  - `foto_actual(hechos, hoy: date, solo_estandar: bool = True) -> pl.DataFrame`: `foto(hechos, hoy, solo_estandar, con_credito=True)` sin `y`.

- [ ] **Step 1: Escribir los tests que fallan.** Cubrir estos casos de población y etiqueta:
  - Población:
    - sin factura en 45 días: fuera;
    - antigüedad de 2 meses: fuera;
    - no estándar con `solo_estandar` True: fuera; con False: dentro;
    - `fr < T`: fuera.
  - Etiqueta:
    - `fr = T+59`: `y = 1`;
    - `fr = T+60`: `y = 0`.
  - Predicción: un cliente con `credito = 1` queda fuera de `foto_actual` pero dentro de `foto` con `con_credito=False`.
  - `fotos_entrenables(date(2026, 12, 17))` termina en `2026-10-01`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): población, etiqueta a 60 días y fotos mensuales`.

### Task 5: Evaluación, línea base, niveles y puerta

**Files:**
- Create: `src/futuisp_analytics/application/churn/evaluacion.py`
- Test: `tests/unit/application/churn/test_evaluacion.py`

**Interfaces:**
- Produces:
  - `puntaje_baseline(df: pl.DataFrame) -> np.ndarray`: `facturas_vencidas * 1000 + dias_sin_pago`, con nulos como 0.
  - `puntaje_regla_vieja(df: pl.DataFrame) -> np.ndarray`: reproduce la etiqueta con la que se entrenó el modelo viejo, que la imitaba con un AUC de 0,9999. Vale `(facturas_vencidas >= 3 & dias_sin_pago > 60) * 1_000_000 + facturas_vencidas * 1000 + dias_sin_pago`, con nulos como 0. Sirve para medir "antes vs después" en las mismas fotos de prueba.
  - `precision_at_k(df: pl.DataFrame, puntaje: np.ndarray, k: int) -> float`: media por foto `T` de la fracción de positivos entre los k de mayor puntaje de esa foto. Si una foto tiene menos de k filas, se usan todas.
  - `lift_decil(df, puntaje) -> float`: media por foto de la tasa de positivos en el decil superior dividida entre la tasa de la foto.
  - `metricas(df, prob: np.ndarray, umbral_alto: float) -> dict`: claves `pr_auc`, `roc_auc`, `brier`, `precision_at_k` (`{"50", "100", "200"}`), `lift_decil` y `positivos`. Incluye también las heredadas, calculadas con `prob ≥ umbral_alto`: `test_accuracy`, `test_precision`, `test_recall`, `test_f1`, `test_roc_auc` (= `roc_auc`) y `cv_roc_auc` (= media de ROC-AUC por foto, ignorando fotos de una sola clase).
  - `umbrales_nivel(tasa_base: float) -> dict[str, float]`: `{"CRÍTICO": 5b, "ALTO": 3b, "MEDIO": 1.5b}`.
  - `nivel(p: float, umbrales) -> str`: CRÍTICO, ALTO, MEDIO o BAJO.
  - `decidir_promocion(m_modelo: dict, m_baseline: dict, min_positivos: int = 60) -> tuple[bool, str]`: aplica la puerta y devuelve un motivo legible en español.
  - `RECOMENDACIONES: dict[str, str]`, con los mismos textos que el `_generar_recomendacion` actual para CRÍTICO, ALTO, MEDIO y BAJO.

- [ ] **Step 1: Escribir los tests que fallan:**
  - `precision_at_k` con 2 fotos construidas a mano.
  - `lift_decil` conocido.
  - Niveles en las fronteras exactas.
  - Puerta con tres casos: el modelo gana, pierde en PR-AUC y hay pocos positivos.
  - Métricas heredadas presentes.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar con `sklearn.metrics` (`average_precision_score`, `roc_auc_score`, `brier_score_loss` y `precision_recall_fscore_support`).
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): métricas para cartera, línea base, niveles y puerta de promoción`.

### Task 6: Entrenamiento temporal calibrado

**Files:**
- Create: `src/futuisp_analytics/application/churn/entrenamiento.py`
- Test: `tests/unit/application/churn/test_entrenamiento.py`

**Interfaces:**
- Consumes: `VARIABLES`, `evaluacion.*` y `calidad.DatasetInvalido`.
- Produces:
  - `particionar(dataset) -> dict[str, list[date]]`: claves `entrenamiento`, `calibracion`, `hueco` y `prueba`, según las Global Constraints. Lanza `DatasetInvalido` si quedan menos de 6 fotos de entrenamiento.
  - `class ModeloChurn`: envuelve el `XGBClassifier` y una calibración Platt (`LogisticRegression` sobre el logit del score crudo), estrictamente monótona.
    - `predecir(df) -> np.ndarray`: probabilidad calibrada 0–1, usando las columnas `VARIABLES` en orden.
    - `booster`: la propiedad para SHAP.
    - Se puede serializar con joblib.
  - `entrenar(dataset, n_jobs: int = 2, optuna_trials: int = 0, optuna_timeout_s: int = 600, semilla: int = 42) -> ResultadoEntrenamientoChurn`, un dataclass con:
    - `modelo: ModeloChurn`;
    - `particion`;
    - `metricas_modelo` y `metricas_baseline` sobre prueba;
    - `metricas_regla_vieja` sobre prueba: informativa, no entra en la puerta;
    - `umbrales`, calculados con la tasa de calibración;
    - `promovido` y `motivo`;
    - `params`;
    - `importancias` (lista de `{"feature", "importance"}`, normalizada y ordenada de mayor a menor).
  - XGBoost se configura así: `tree_method="hist"`, `n_jobs=n_jobs`, `scale_pos_weight = neg/pos` del entrenamiento, `eval_metric="aucpr"`, y `max_depth=4, n_estimators=300, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, min_child_weight=5` por defecto.
  - Con Optuna (`trials > 0`): `TPESampler(seed)`, `timeout`; el objetivo es la PR-AUC sobre calibración y la búsqueda nunca mira la prueba.
  - El modelo entregado es el que se evaluó: entrenado con entrenamiento y calibrado con calibración, sin reentrenar.

- [ ] **Step 1: Escribir los tests que fallan.** Usar un dataset sintético de unas 16 fotos de 400 filas, donde `y` depende de `facturas_vencidas` y `dias_sin_pago` con ruido y semilla fija:
  - `test_particion_exacta`: 4 de prueba, 2 de hueco, 3 de calibración y 7 de entrenamiento, y las fotos no se solapan.
  - `test_modelo_supera_ruido`: PR-AUC del modelo mayor que la tasa base.
  - `test_probabilidades_calibradas_en_0_1`.
  - `test_prueba_no_usada`: entrenar con `y` aleatorizado solo en las fotos de prueba no cambia el modelo. Las predicciones sobre las filas de entrenamiento deben ser idénticas.
  - `test_pocas_fotos_invalido`.
  - `test_serializable_joblib`: hace el round-trip en `tmp_path`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde, con los tests de entrenamiento por debajo de 20 s.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): entrenamiento temporal XGBoost calibrado con puerta vs línea base`.

### Task 7: Explicaciones y puntuación

**Files:**
- Create: `src/futuisp_analytics/application/churn/explicacion.py`
- Create: `src/futuisp_analytics/application/churn/puntuacion.py`
- Test: `tests/unit/application/churn/test_puntuacion.py`

**Interfaces:**
- Produces:
  - `TEXTOS: dict[str, str]`: plantilla en español para cada nombre de `VARIABLES`, con `{v}` para el valor. Ejemplo: `"facturas_vencidas": "Tiene {v:.0f} factura(s) vencida(s) sin pagar"`.
  - `explicar(modelo: ModeloChurn, df: pl.DataFrame, top: int = 3) -> list[list[dict]]`: usa SHAP `TreeExplainer(modelo.booster)`. Para cada fila devuelve hasta `top` dicts `{"feature", "valor", "impacto_shap", "direccion", "explicacion", "magnitud"}`, ordenados por `|impacto|` de mayor a menor. `direccion` vale "aumenta_riesgo" o "reduce_riesgo".
  - `puntuar(modelo, umbrales, foto_df) -> pl.DataFrame`: columnas `usuario_id, probabilidad (0–1), nivel, facturas_pendientes (= facturas_vencidas Int64), deuda_total (= deuda_vencida), promedio_dias_pago (null→0), pagos_puntuales (= pct_puntual_6m), total_facturas, factores (List[Utf8] con los textos), shap_json (Utf8)`. Se ordena por probabilidad de mayor a menor.

- [ ] **Step 1: Escribir los tests que fallan.** Con un modelo entrenado en el dataset sintético de la Task 6 (fixture compartida en `tests/unit/application/churn/conftest.py`), comprobar:
  - las columnas y tipos de `puntuar`;
  - que el orden es descendente;
  - que el nivel es coherente con `umbrales`;
  - que `explicar` devuelve 3 elementos con textos sin `{`;
  - que cada variable de `VARIABLES` tiene texto en `TEXTOS`.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): puntuación con niveles y explicaciones SHAP en español`.

### Task 8: Almacén, jobs y CLI

**Files:**
- Create: `src/futuisp_analytics/infrastructure/ml/almacen_churn.py`
- Create: `src/futuisp_analytics/application/churn/jobs.py`
- Create: `src/futuisp_analytics/cli/churn.py`
- Test: `tests/unit/infrastructure/test_almacen_churn.py`
- Test: `tests/unit/application/churn/test_jobs.py`

**Interfaces:**
- Produces:
  - `AlmacenChurn(base: Path = Path("models"))`. Todas las escrituras son atómicas: se escribe en un archivo `.tmp` y luego se hace `os.replace`.
    - `guardar_modelo(version: str, resultado: ResultadoEntrenamientoChurn, dataset: pl.DataFrame, calidad: dict, depuracion: dict, solo_estandar: bool) -> None`. Escribe:
      - `churn/<version>/modelo.joblib`;
      - `churn/<version>/dataset.parquet`;
      - una entrada en `churn/metadata.json`, con `version, entrenado_en (ISO), promovido, motivo, metricas, baseline, regla_vieja, umbrales, particion (ISO), params, importancias, calidad, depuracion, solo_estandar, variables, dataset_sha256`.
      - Si `promovido`, escribe `churn/ACTUAL` con la versión.
    - `cargar_actual() -> tuple[ModeloChurn, dict] | None`.
    - `listar() -> list[dict]`.
    - `guardar_predicciones(df, fecha: date, version: str)`: escribe `churn/predicciones/<fecha>.parquet` y un `ULTIMA` con `{"fecha", "version"}`.
    - `cargar_predicciones() -> tuple[pl.DataFrame, dict] | None`: tiene caché en proceso por mtime de `ULTIMA`.
    - `archivar_legado()`: mueve `models/churn_model_*.pkl` y el `metadata.json` viejo a `models/legacy/`. Es idempotente.
  - `jobs.entrenar(fuente: FuenteHechosChurn, almacen, hoy: date, solo_estandar=True, optuna_trials=0, n_jobs=2) -> dict`: depurar, luego `construir_dataset` con `fotos_entrenables(hoy)`, después `validar`, `entrenar` y `guardar_modelo`. Si fue promovido, ejecuta `jobs.puntuar`. Devuelve un resumen. Si `DatasetInvalido` se propaga, no guarda nada.
  - `jobs.puntuar(fuente, almacen, hoy, solo_estandar=True) -> dict`: `cargar_actual`, luego depurar, `foto_actual`, `puntuar` y `guardar_predicciones`. Si no hay modelo actual, lanza un error claro.
  - CLI: `python -m futuisp_analytics.cli.churn {entrenar,puntuar} [--todos] [--optuna N] [--archivar-legado]`.
    - Fija `OMP_NUM_THREADS`/`POLARS_MAX_THREADS` a 2 si no vienen ya en el entorno, **antes** de importar polars y xgboost.
    - Abre la BD con `db_manager` e imprime un resumen JSON.
    - Termina con código 0 si todo va bien, 2 si `DatasetInvalido` y 1 si hay cualquier otro error.

- [ ] **Step 1: Escribir los tests que fallan:**
  - Almacén en `tmp_path`:
    - round-trip de modelo y metadata;
    - un modelo no promovido no cambia `ACTUAL`;
    - caché de predicciones por mtime;
    - `archivar_legado` idempotente.
  - Jobs con una `FuenteHechosChurn` falsa que genere hechos sintéticos de unos 20 meses:
    - `entrenar` produce metadata y predicciones;
    - con un dataset inválido no guarda nada y lanza la excepción.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q`. Resultado esperado: verde.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(churn): almacén versionado, jobs entrenar/puntuar y CLI`.

### Task 9: API de churn de solo lectura y retiro del código viejo

**Files:**
- Modify: `src/futuisp_analytics/interfaces/api/v1/endpoints/ml.py`, que se reescribe.
- Modify: `src/futuisp_analytics/interfaces/api/v1/schemas/ml.py`, solo para añadir campos opcionales.
- Create: `src/futuisp_analytics/application/churn/consultas.py`, con el caso de uso de lectura.
- Delete:
  - `infrastructure/ml/feature_extractor.py`, `model_trainer.py` y `model_storage.py`;
  - `application/use_cases/predecir_churn.py` y `entrenar_modelo_churn.py`;
  - los tests de esos módulos: `test_feature_extractor_query.py`, `test_feature_extractor_dataframe.py`, `test_entrenar_dataset_info.py` y `test_model_info.py`. Se sustituyen por los nuevos.
- Test: `tests/unit/interfaces/test_ml_endpoints.py`

**Interfaces:**
- Consumes: `AlmacenChurn` (lectura) y `FuenteHechosChurn.contactos`.
- Produces:
  - `ConsultasChurn(almacen, contactos: Callable[[list[int]], Awaitable[pl.DataFrame]])`:
    - `async usuario(id) -> dict | None`, con la forma de `PrediccionUsuario`. `recomendacion` sale de `RECOMENDACIONES[nivel]`. `nombre_completo` = nombre.
    - `async batch(riesgo_minimo: float | None, limit: int | None) -> dict`, con la forma de `ResultadoBatch`. Por defecto `riesgo_minimo` = `umbrales["ALTO"]·100`.
    - `info() -> dict`, con la forma de `InfoModelo`: las métricas heredadas más los opcionales `pr_auc, precision_at_k, lift_decil, brier, baseline, promovido, umbrales_nivel, calidad`, y `dataset.solo_estandar`.
    - `listar() -> dict`, con la forma de `ListaModelos`. `ModeloDisponible` se mapea así: `model_name` = versión, `saved_at` = `entrenado_en`, `test_accuracy` y `test_roc_auc`.
    - Si no hay predicciones o no hay modelo, lanza `SinPredicciones`.
  - Endpoints:
    - `POST /ml/train/churn`: 410 con `detail` que incluye el comando `docker compose --profile jobs run --rm churn-job entrenar`.
    - `GET /ml/model/info` y `/ml/model/list`: 503 si no hay modelo.
    - `GET /ml/predict/churn/batch`: `riesgo_minimo` es `Query(None, ge=0, le=100)`.
    - `GET /ml/predict/churn/{id}`: 404 con motivo "fuera de la población evaluada (no estándar, <3 meses, sin facturación en 45 días o retirado)".
    - Sin caché Redis: el parquet ya está en memoria.
    - Se mantiene el parámetro `solo_estandar` del batch por compatibilidad, pero se ignora. Lo que manda es cómo se puntuó, y la respuesta lo indica en la metadata de `info`.

- [ ] **Step 1: Escribir los tests que fallan.** Usar `TestClient` y `dependency_overrides` con un almacén en `tmp_path` y contactos falsos:
  - 410 en train;
  - 503 sin predicciones;
  - 404 si el cliente no está;
  - 200 de usuario con todos los campos de `PrediccionUsuario`;
  - el batch filtra por el umbral por defecto y respeta `limit` y el orden;
  - `info` incluye las métricas heredadas y las nuevas.
- [ ] **Step 2:** Ejecutar los tests. Resultado esperado: FAIL.
- [ ] **Step 3:** Implementar y borrar el código viejo. Verificar con `grep -rn "feature_extractor\|model_trainer\|ModelStorage\|PredecirChurn\|EntrenarModeloChurn" src tests` que no quedan referencias.
- [ ] **Step 4:** Ejecutar `.venv/bin/pytest -q -W error`. Resultado esperado: verde y sin advertencias.
- [ ] **Step 5:** Hacer commit con el mensaje `feat(api): churn de solo lectura sobre predicciones precalculadas; retira el modelo viejo`.

### Task 10: Límites de recursos y servicio de job

**Files:**
- Modify: `docker-compose.yml`
  - En `api`: `cpus: "2"` y `mem_limit: 1536m`.
  - Nuevo servicio `churn-job`: misma `build` e imagen que `api`, `profiles: ["jobs"]`, mismo `env_file` y volúmenes `./models:/app/models` y `./logs`, `entrypoint: ["python", "-m", "futuisp_analytics.cli.churn"]`, `cpus: "2"`, `mem_limit: 3g`, `environment: OMP_NUM_THREADS=2, POLARS_MAX_THREADS=2, OPENBLAS_NUM_THREADS=2, MKL_NUM_THREADS=2`, `restart: "no"` y `depends_on: redis`.
- Modify: `Dockerfile`. Quitar `COPY models/ ./models/` y crear `/app/models` con dueño `appuser`.
- Create: `scripts/churn_job.sh`. Ejecuta `docker compose --profile jobs run --rm churn-job "$@"` desde la raíz del repo y registra en `logs/churn_job.log`.
- Modify: `README` o `docs/` con una sección corta "Churn: jobs y cron sugerido", con la línea de cron diaria (`0 5 * * * .../scripts/churn_job.sh puntuar`) y la mensual (`0 4 1 * * .../scripts/churn_job.sh entrenar`). No se instala.

- [ ] **Step 1:** Ejecutar `docker compose config` y `docker compose --profile jobs config`. Resultado esperado: sin errores, con los límites visibles en la salida (`cpus`, `mem_limit`) para `api` y `churn-job`.
- [ ] **Step 2:** Ejecutar `bash -n scripts/churn_job.sh`. Resultado esperado: OK.
- [ ] **Step 3:** Hacer commit con el mensaje `chore(infra): límites de CPU/RAM para api y job de churn aislado`.

---

## Verificación final y despliegue (controlador)

0. **Medición "antes"** (hecha el 2026-12-17, antes de implementar):
   - Métricas y latencias del modelo en producción.
   - Su top 1000 de riesgo, guardado en `models/comparacion/viejo_2026-12-17.json` (solo ids y probabilidades).
   - Al terminar, escribir `docs/superpowers/specs/2026-12-17-churn-antes-despues.md` con una tabla antes/después que incluya:
     - métricas honestas (regla vieja frente a la línea base frente al modelo nuevo, en las mismas fotos de prueba);
     - latencia de los endpoints;
     - RAM de la API;
     - tiempo y RAM del job.
   - El 2027-02-17 se cotejan los retiros reales contra el top 100 del viejo y el top 100 del nuevo de hoy (comparación prospectiva).

1. Construir la imagen nueva **sin reiniciar la API**.
2. Ejecutar `scripts/churn_job.sh entrenar --archivar-legado`, que es de solo lectura sobre la BD. Revisar:
   - reporte de calidad;
   - métricas frente a la línea base;
   - promoción;
   - tiempo y memoria del job con `docker stats`, por debajo de 3 GB.
3. Si no se promovió, informar al usuario con las métricas y no desplegar la API de churn.
4. Si se promovió, ejecutar `puntuar` (lo hace `entrenar` automáticamente). Después reiniciar la API y probar `/ml/model/info`, `/ml/predict/churn/batch` y un usuario. Comprobar que `/analytics/*` sigue funcionando.
5. Proponer al usuario la instalación del cron.
