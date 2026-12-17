# Modelo de churn temporal: dataset confiable, entrenamiento aislado y métricas útiles para cartera

**Proyecto 2 de 3.** El proyecto 1 (base del score unificada) ya está desplegado.

## Intención

Cartera, el equipo de cobranza, necesita cada mes una lista de clientes con alta probabilidad de **retirarse en los próximos 60 días**, para gestionarlos antes de que se vayan.

El modelo actual no sirve para esto:
- **La etiqueta se deriva de las mismas variables que el modelo recibe.** Un cliente es "riesgo" si tiene ≥3 facturas pendientes y >60 días sin pagar, y esos mismos datos son variables de entrada. Por eso su AUC es 0,9999.
- **Mira el estado actual** (RETIRADO/SUSPENDIDO hoy) en vez de anticipar el futuro.
- **Se entrena dentro del proceso de la API.** XGBoost usa todos los núcleos, y un entrenamiento puede tumbar el servidor que comparte con otros servicios.

El usuario quiere lo más importante: **un dataset confiable, depurado de los datos que corrompen el entrenamiento**, un modelo robusto, eficiente y estable, y **límites de CPU y RAM** para que nunca afecte al servidor. Delegó el cómo ("recomiéndame lo mejor").

## Hallazgos medidos (producción, solo lectura, 2026-12-17)

**Hechos brutos**
- Se obtienen en 3 consultas, unos 11 s en total:
  - facturas con primer pago: 366k filas, 10,3 s;
  - clientes: 15k filas;
  - tickets de soporte: 11,9k filas.
- Con ellos se construyeron en Polars 28 fotos mensuales (2024-07 → 2026-10) con 158k filas cliente-mes.
- Tasa base: **3,03 %** de retiros en los 60 días siguientes.

**Señales con lift real**

| Señal en la fecha de la foto | Retiro a 60 días |
|---|---|
| 1 factura vencida e impaga | 13,1 % (4,6×) |
| 35–50 días sin pagar | 11,3 % (3,7×) |
| 50–70 días sin pagar | 16,0 % (5,3×) |
| ≥3 tickets de soporte en 90 días | 5,5 % (1,8×) |
| Antigüedad menor a 1 año | 3,8 % (1,3×) |
| ≥5 pagos tardíos en 6 meses | 1,5 % (0,5×): el moroso crónico **no** se va |

**Datos que corrompen el entrenamiento**
- 1.736 clientes RETIRADO sin `fecha_retirado`. No se sabe cuándo se fueron, así que se excluyen.
- Fechas `0000-00-00` que el driver devuelve como texto, mezcladas con fechas reales. Rompen la conversión de tipos.
- 304 retiros a menos de 90 días de la primera factura. Son fallas de instalación, no churn de cartera.
- 81 retirados sin ninguna factura.
- 4 clientes con facturas emitidas más de 45 días después de su retiro.
- `credito` y otros estados del presente (estado actual, `fecha_suspendido`, `mora`, `reconexion` de `tblavisouser`) **filtran el futuro**:
  - Por ejemplo, un cliente con crédito hoy tiene un 0,2 % de churn en el pasado, porque el crédito existe *después* de la foto.
  - Ninguno se usa como variable.
- El historial de suspensiones en `logsistema` solo cubre ~6 meses, así que no se usa.

**Infraestructura**
- El servidor tiene 16 CPU y 31 GB de RAM, compartidos con más de 7 servicios.
- La API (2 workers de uvicorn) no tiene límites y hoy usa ~520 MB.

## Metas

1. **Dataset en el tiempo (point-in-time), una sola fuente.**
   - Un extractor lee los hechos brutos en solo lectura, con fechas normalizadas en SQL (`CAST(... AS CHAR)` y conversión segura a fecha o NULL).
   - Un constructor en Polars arma las fotos mensuales. **Toda variable usa solo hechos con fecha < T.**
   - La misma función construye la foto de "hoy" para predecir. No hay divergencia entre entrenamiento y predicción.
2. **Depuración explícita y auditable.**
   - Cada regla de exclusión es una función con nombre y test.
   - El entrenamiento guarda un **reporte de calidad**: filas antes y después, conteo por regla, tasa de churn por foto.
   - Si una métrica de calidad sale de rango, el entrenamiento **falla en vez de producir un modelo malo**:
     - menos de 50k filas;
     - tasa de churn fuera de 0,5–15 %;
     - una foto con 0 positivos;
     - otras condiciones equivalentes.
3. **Etiqueta y población.**
   - Etiqueta: `y = 1` si `fecha_retirado ∈ [T, T+60)`.
   - Población de cada foto:
     - facturado en los últimos 45 días antes de T;
     - no retirado antes de T;
     - antigüedad ≥ 3 meses;
     - por defecto solo clientes estándar (`diapago=2`, `corteautomatico=15`, sin crédito).
   - Solo se usan fotos cuyo horizonte ya terminó (T+60 ≤ hoy).
4. **Validación temporal honesta.**
   - Se entrena con las fotos antiguas y se prueba con las últimas 3. Entre ambas hay un **hueco de 2 fotos** para que la etiqueta de las de entrenamiento no se solape con el período de prueba.
   - Nunca se usa un split aleatorio.
5. **Modelo.**
   - XGBoost, que ya es dependencia, con desbalance manejado (`scale_pos_weight`).
   - Probabilidades **calibradas** (Platt sobre el logit, ajustada en un tramo de validación temporal; preserva el orden del modelo. Se descartó la isotónica porque sus escalones crean empates que degradan el top-K: medido en datos reales, PR-AUC 0,048 frente a 0,055).
   - Optuna es opcional, acotado en trials y en tiempo.
6. **Métricas que importan a cartera.**
   - **precision@K**: de los K clientes con más riesgo de cada foto de prueba, cuántos se retiraron. K = 50, 100 y 200.
   - **lift del decil superior**.
   - PR-AUC, ROC-AUC y Brier (calibración).
   - Todo se compara contra una **línea base de reglas**: puntaje = factura vencida impaga + días sin pago.
   - **Puerta de despliegue:** el modelo se publica como "actual" solo si supera a la línea base en precision@100 y en PR-AUC. Si no, se guarda como candidato rechazado y el actual no cambia.
7. **Entrenamiento y puntuación fuera de la API, con recursos limitados.**
   - Se ejecuta un **job** CLI (`python -m futuisp_analytics.cli.churn entrenar|puntuar`) en un servicio de compose con el perfil `jobs`. Usa la misma imagen y el volumen `models/`, con los límites:
     - `cpus: 2`, `mem_limit: 3g`;
     - `OMP_NUM_THREADS=2`, `POLARS_MAX_THREADS=2`, XGBoost con `n_jobs=2`.
   - `puntuar` calcula la foto de hoy para los clientes activos y guarda las predicciones con:
     - probabilidad calibrada;
     - nivel;
     - top 3 factores SHAP;
     - métricas visibles del cliente.

     El resultado va a `models/predicciones/<fecha>.parquet`.
   - **La API solo lee** el último parquet de predicciones y el modelo ya entrenado. No entrena ni extrae el dataset.
   - La API también recibe límites: `cpus: 2`, `mem_limit: 1536m`.
8. **Niveles de riesgo según el lift sobre la tasa base de validación**, guardados en metadata:
   - CRÍTICO ≥ 5× la base;
   - ALTO ≥ 3×;
   - MEDIO ≥ 1,5×;
   - BAJO en el resto.
9. **Versionado y trazabilidad.** Cada modelo guarda en `metadata.json`:
   - versión;
   - fecha;
   - hash del dataset;
   - lista de variables;
   - umbrales de nivel;
   - reporte de calidad;
   - métricas del modelo y de la línea base;
   - parámetros;
   - si fue promovido.

   El dataset de entrenamiento se guarda en parquet (`models/datasets/<version>.parquet`) para poder auditarlo.
10. **Código limpio por capas, reemplazando el actual.**
    - Se eliminan `feature_extractor.py` (SQL de 700 líneas), `model_trainer.py` y la lógica de los casos de uso viejos.
    - Estructura nueva:
      - `infrastructure/ml/hechos_churn.py`: extracción SQL.
      - `application/churn/`: dataset, calidad, etiqueta, variables, entrenamiento, evaluación y línea base, en Polars y sklearn, sin FastAPI.
      - `infrastructure/ml/`: almacenamiento de modelos y predicciones.
      - `cli/churn.py`: los jobs.
      - Endpoints delgados.
    - Las reglas de dominio (días de corte, estándar) se reutilizan de `reglas_pago` y `PoliticaClienteEstandar`.

## No-metas

- Variables de señal ONU: documentadas para una sesión futura en `2026-12-17-churn-onu-pendiente.md` (historial de solo 90 días; no hay fotos entrenables todavía).
- Cambiar el score de pagos (proyecto 1).
- Métricas de observabilidad del sistema (proyecto 3).
- Programar el cron en el host. Se entrega el comando y se instala solo si el usuario lo aprueba al desplegar.

## Anti-metas

- Cualquier variable calculada con datos de fecha ≥ T (fuga).
- Entrenar dentro del proceso de la API, o un job sin límites de CPU y RAM.
- Promover un modelo que no le gana a la línea base.
- Escribir en la BD de MikroWisp.
- Romper los campos JSON de `PrediccionUsuario`, `UsuarioEnRiesgo` y `ResultadoBatch` que consume el frontend.

## Enfoques considerados

- **A (elegido):** hechos brutos extraídos una vez, y fotos en el tiempo armadas en Polars, que se pueden testear con datos sintéticos.
- **B:** reparar el SQL actual. Construir fotos en el tiempo en SQL es lento (cada foto repite una agregación de unos 3 s), frágil y difícil de testear. Descartado.
- **C:** reglas sin ML. Se incluye como **línea base obligatoria** dentro de A.

## Decisiones de construcción (mis llamadas)

- **Variables, todas con datos < T.**
  - Pago:
    - facturas vencidas e impagas a T;
    - días desde el último pago;
    - pagos puntuales (≤10 días) y tardíos (>corte) en 3 y 6 meses;
    - promedio de días de pago en 6 meses;
    - tendencia de los últimos 3 meses frente a los 3 anteriores;
    - deuda vencida / monto promedio.
  - Facturación: monto promedio y cambio del último monto frente al promedio.
  - Antigüedad en meses.
  - Soporte: tickets en 30 y 90 días.
  - Calendario: mes de la foto.
  - Atributos estables: zona y estrato, sin cambios temporales conocidos.
- **Definición de pago.** Primer pago = `MIN(operaciones.fecha_pago)` con `cobrado > 0`, la misma fuente que el score.
- **Reglas de corte.** Factura vencida a T = emitida en `T - corte_efectivo - 1` o antes, y sin pago antes de T. Usa la regla de dominio.
- **Fotos.** El día 1 de cada mes, desde 2024-07 hasta la última con horizonte completo. Antes de 2024-07 hay pocos retiros con fecha.
- **Optuna.** Desactivado por defecto. Si se activa: máximo 30 trials y 10 minutos, con validación temporal.
- **Puntuación.** Batch diario por CLI. Si el job no ha corrido, la API responde 503 con un mensaje claro.
- **SHAP.** Se calcula en el job para todos los clientes puntuados (TreeExplainer, alrededor de 6k filas) y se guarda. La API no calcula SHAP.

## Aclaraciones tras la revisión del builder (mis llamadas)

1. **Cliente sin predicción.** `GET /predict/churn/{id}` responde **404** con `detail` que explica el motivo.
   - Fuera de la población evaluada: no estándar, menos de 3 meses, sin facturación en 45 días o retirado.
   - Cliente que no existe.
   - La API no puntúa en el momento.
2. **Datos de contacto.** El parquet de predicciones **no guarda datos personales** (nombre, teléfono, correo, dirección); solo `usuario_id`, probabilidad, nivel, factores y métricas numéricas.
   - La API completa el contacto con una consulta de solo lectura por clave primaria (`usuarios WHERE id IN (...)`). Es barata y no es extracción de dataset.
   - `deuda_total`, `facturas_pendientes`, `promedio_dias_pago`, `pagos_puntuales` y `total_facturas` salen del parquet, calculados en la foto de hoy.
3. **Contrato de la API de modelo.**
   - `POST /ml/train/churn` responde **410 Gone** con el comando exacto del job. Entrenar en la API está prohibido.
   - `MetricasModelo`, `DatasetInfo` y `ModeloActual` conservan sus campos obligatorios. Se calculan sobre el tramo de prueba temporal y con el umbral del nivel ALTO:
     - `test_accuracy`, `test_precision`, `test_recall`, `test_f1` y `test_roc_auc`.
     - `cv_roc_auc` = media de ROC-AUC por foto de prueba.
     - `samples_train` y `samples_test` = filas cliente-mes.
     - `churn_rate` = % de positivos.
   - Se añaden campos opcionales nuevos: `pr_auc`, `precision_at_k`, `lift_decil`, `brier`, `baseline`, `promovido`, `umbrales_nivel` y `calidad`.
4. **Probabilidad y umbral del batch.** `probabilidad_retiro` = probabilidad calibrada × 100.
   - En `/predict/churn/batch`, `riesgo_minimo` deja de tener valor por defecto fijo. Si no se envía, se usa el umbral del nivel **MEDIO** guardado en metadata. Con datos reales, ALTO dejaba 1 cliente y MEDIO deja unos 300.
   - Si se envía, se respeta.
   - La respuesta mantiene `riesgo_minimo` con el valor aplicado.
5. **Primer despliegue y transición.** Con la imagen nueva se ejecutan `entrenar` y luego `puntuar` **antes** de reiniciar la API.
   - `entrenar` ejecuta `puntuar` automáticamente si el modelo resulta promovido.
   - Si la API arranca sin predicciones, los endpoints de predicción responden 503 con mensaje. Los demás siguen funcionando.
   - El modelo viejo no es compatible con el nuevo formato. Se archiva en `models/legacy/` y no se usa.
   - Se quita `COPY models/` del Dockerfile: los modelos viven solo en el volumen.
6. **Retiro y reactivación.**
   - `fecha_retirado` se usa como evento solo si el cliente está hoy en RETIRADO. Si está activo o suspendido con una `fecha_retirado` vieja, es un reactivado: se ignora la fecha y se cuenta en el reporte de calidad.
   - La población de predicción **incluye SUSPENDIDOS**, siempre que cumplan la regla de población (facturados en los últimos 45 días), igual que en entrenamiento.
7. **Filtro estándar en el tiempo.**
   - En las fotos históricas solo se filtra por plantilla `diapago=2` y `corteautomatico=15`, que es estable.
   - **`credito` no se usa en entrenamiento**, porque es un estado del presente y filtraría el futuro.
   - En la predicción de hoy se aplica el filtro estándar completo del proyecto 1, crédito incluido.
8. **Tramos temporales y puerta.**
   - Las fotos ordenadas se reparten así: entrenamiento (las más antiguas), calibración (las 3 siguientes), un hueco de 2, y prueba (las últimas 4).
   - La puerta se aplica sobre la **media en las 4 fotos de prueba**. El modelo pasa si `pr_auc ≥ baseline.pr_auc` y `precision@100 ≥ baseline.precision@100`.
   - Para promover se exige un número mínimo de positivos en prueba: ≥ 60. Si no se alcanza, el modelo no se promueve y se reporta.
   - *(Revisado tras la revisión final.)* El modelo de producción es **exactamente el evaluado**: se entrena con el tramo de entrenamiento y se calibra con el de calibración, sin reentrenar. Así lo que se publica es lo que pasó la puerta. El reentreno mensual va incorporando las fotos recientes.
9. **Parquet sin dependencias nuevas.** Polars escribe y lee parquet de forma nativa; `pyarrow` no está en la imagen y no hace falta.
   - El job usa la misma imagen y el mismo usuario (uid 1000), que ya es dueño de `models/`.

## Ajustes tras la revisión final

- **Foto de predicción.** El entrenamiento usa fotos del día 1 de cada mes, así que la predicción también usa `T` = día 1 del mes en curso. A mitad de mes la factura del ciclo actual aparece "vencida" para muchos clientes normales: 8,4 % el día 17 frente a 1 % el día 1, una distribución que el modelo nunca vio. Por eso el cron recomendado es mensual. *Mejora futura:* fotos quincenales (día 1 y día 16) para refrescar la lista a mitad de mes.
- **Margen de etiqueta.** Solo se usan fotos con `T + 60 + 15 días ≤ hoy`, porque los retiros pueden registrarse días después.
- **Facturas anuladas.** El extractor excluye las facturas anuladas usando su estado actual. Solo 37 de 3.397 retirados (1,1 %) tienen una factura anulada antes del retiro: la fuga es despreciable y queda documentada.

## Decisión del usuario sobre la puerta (2026-12-17)

Con datos reales, el modelo supera a la línea base en PR-AUC (0,055 frente a 0,048), lift (1,81 frente a 1,42) y precision@200, pero pierde por 0,0075 en precision@100, unos 3 clientes de 400. Unos 9 de cada 10 retiros vienen de clientes que pagaban con normalidad.

El usuario eligió la opción 1. Se promueve si se cumplen todas estas condiciones:
- PR-AUC ≥ la de la línea base;
- lift del decil superior ≥ el de la línea base;
- precision@100 ≥ la de la línea base − 0,01;
- al menos 60 positivos en el tramo de prueba.

## Lo que queda al implementador

Nombres internos de los módulos y helpers, la estructura exacta de los parquet y el formato del reporte de calidad, siempre dentro de las capas descritas.
