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

*(Se completa al terminar el proyecto 2.)*

## Comparación prospectiva (2027-02-17)

Retiros reales entre el 2026-12-17 y el 2027-02-15:
- dentro del top 100 del modelo viejo;
- dentro del top 100 del modelo nuevo de hoy.
