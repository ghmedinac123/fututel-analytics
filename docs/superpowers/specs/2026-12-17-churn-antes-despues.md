# Churn: medición antes y después

## Antes (modelo `churn_model_2026-12`, medido el 2026-12-17 en producción)

| Métrica | Valor | Comentario |
|---|---|---|
| ROC-AUC reportado | 0,9999 | Inflado: la etiqueta se deriva de sus propias variables (fuga) |
| Accuracy, precisión, recall y F1 reportados | 0,995 / 0,996 / 0,980 / 0,988 | Miden la copia de una regla, no la predicción de retiros |
| Tasa de "churn" en su dataset | 19,1 % | La tasa real de retiro a 60 días es ~3 % |
| Clientes con probabilidad ≥ 50 % (batch) | 9 | 5 de ellos con ≥ 90 % |
| Ejemplo: cliente 5069 | 0,08 % "MUY BAJO" | |
| Latencia `/ml/predict/churn/batch` en frío | 1,39 s | En caliente (Redis): 3 ms |
| Latencia `/ml/predict/churn/{id}` | 0,10 s | |
| Latencia `/ml/model/info` | 12 ms | |
| RAM de la API | 530 MiB, sin límite | |
| Entrenamiento | Dentro del proceso de la API, sin límite de CPU | Riesgo para el servidor |
| Validación | Split aleatorio | No mide el futuro |

Top 1000 guardado para la comparación prospectiva: `models/comparacion/viejo_2026-12-17.json`.

## Después

Medido el 2026-12-17 con datos reales (réplica de solo lectura). El modelo se evaluó sobre el tramo de prueba: 4 fotos mensuales, de 2026-07-01 a 2026-10-01, con 726 retiros reales que el modelo nunca vio.

| Métrica | Antes (modelo viejo) | Regla vieja / línea base | Después (modelo nuevo) |
|---|---|---|---|
| ROC-AUC | 0,9999 (fuga: inválida) | 0,518 | 0,557 |
| PR-AUC | — | 0,048 | **0,054** (+14 %) |
| Lift del decil superior | — | 1,42× | **1,61×** |
| Precisión top 50 | — | 18,0 % | 18,5 % |
| Precisión top 100 | — | 12,5 % | 11,5 % |
| Precisión top 200 | — | 8,0 % | 8,5 % |
| Tasa de "churn" que asumía | 19,1 % | — | 3,1 % (la real) |
| Brier (calibración) | — | — | 0,033 |

**Operación**
- Entrenamiento completo (extracción, depuración, 28 fotos, ajuste, evaluación, SHAP y puntuación): 23–25 s, ~507 MB, en un contenedor aparte limitado a 2 CPU y 3 GB.
- La API ya no entrena ni consulta la BD para predecir: lee un parquet precalculado. Sus límites son 2 CPU y 1,5 GB.
- Predicción del 2026-12 (foto del día 1): 5.381 clientes, de ellos 3 en ALTO, 97 en MEDIO y el resto en BAJO. Solo el 1,6 % tiene una factura vencida, igual que en el entrenamiento.
- Cada cliente trae sus factores SHAP en texto.

**Lectura honesta.** El churn de Futuisp es difícil de anticipar con datos de pago: cerca del 90 % de los que se retiran pagaban con normalidad. El modelo nuevo mejora la regla vieja en el ranking global (PR-AUC y lift) y empata en el top 100. Las ganancias grandes vendrán de señales nuevas: la ONU (ver `2026-12-17-churn-onu-pendiente.md`), la calidad del servicio y los tickets. Comparación prospectiva pendiente para el 2027-02-17: retiros reales frente al top 1.000 viejo guardado y la lista nueva.

## Comparación prospectiva (2027-02-17)

Retiros reales entre el 2026-12-17 y el 2027-02-15:
- dentro del top 100 del modelo viejo;
- dentro del top 100 del modelo nuevo de hoy.

## Regla de suspensión real (2026-12-18)

La regla de períodos pasa a usar la fecha de suspensión real de cada factura: vencimiento más los días de gracia del cliente (ver `2026-12-18-fecha-suspension-real-design.md`). Se midió con datos reales de la réplica, en solo lectura.

### Score: facturas por período (ranking, clientes estándar, todo el historial)

| Período | Regla anterior | Regla nueva | Cambio |
|---|---|---|---|
| ÓPTIMO (hasta el día 10) | 116.817 | 95.678 | −21.139 |
| ACEPTABLE (del 11 a la suspensión) | 43.890 | 72.543 | +28.653 |
| CRÍTICO (hasta 14 días tras la suspensión) | 25.351 | 17.888 | −7.463 |
| PENDIENTE | 1.465 | 1.413 | −52 |

- **Hacia dónde se mueven:** casi todo pasa de ÓPTIMO a ACEPTABLE (pagos del día 11) y de CRÍTICO a ACEPTABLE (pagos el mismo día de la suspensión).
- **Clientes por población:** estándar 5.480, con gracia especial (el nuevo valor por defecto) 5.666, es decir 186 más, y todos 5.863.
- **Ranking en frío:** estándar tarda 4,3 s con la regla anterior y 4,8 s con la nueva; todos, 3,0 s y 3,6 s. Queda dentro del +20 % permitido.

### Churn con las variables nuevas (tramo de prueba, regla nueva)

| Población | Modelo | PR-AUC | Lift del decil superior | Precisión top 100 |
|---|---|---|---|---|
| estándar | modelo vigente (2026-12-17) | 0,0538 | 1,64× | 11,75 % |
| estándar | candidato reentrenado | 0,0532 | 1,78× | 11,75 % |
| estándar | línea base | 0,0478 | 1,42× | 12,5 % |
| con gracia | modelo vigente | 0,0535 | 1,66× | 12,5 % |
| con gracia | candidato reentrenado (no promovido) | 0,0530 | 1,62× | 11,75 % |
| con gracia | línea base | 0,0498 | 1,48× | 14,25 % |

- **El modelo vigente aguanta la regla nueva.** Medido con las variables nuevas, rinde lo mismo que cuando se entrenó (PR-AUC 0,054), así que el desfase de definiciones no lo degrada.
- **El candidato con gracia no se promueve.** La puerta lo rechazó porque la línea base, con la regla nueva, sube en el top 100 (14,25 %). La diferencia es de 2 a 3 clientes sobre 100: ruido.
- **Qué queda en producción:** sigue el modelo vigente y el cron del 1 de cada mes reintenta.
- **Lectura:** la fecha de suspensión real es buena señal por sí sola, porque la línea base mejora. El modelo no gana más con ella porque ya veía las facturas vencidas.
