# Churn: jobs y cron sugerido

El churn se calcula fuera de la API, en el servicio aislado `churn-job`
(perfil `jobs` de Docker Compose). La API solo lee las predicciones ya
calculadas.

## Jobs

- `puntuar`: puntúa la base actual con el modelo promovido y escribe las predicciones.
- `entrenar`: entrena el modelo, lo compara con la línea base y lo promueve solo si pasa la puerta. Si el modelo se promueve, `entrenar` puntúa automáticamente.

Opciones: `--poblacion {estandar,con_gracia,todos}`, `--todos`, `--optuna N`, `--archivar-legado`, `--models-dir PATH`.

## Comando

```bash
scripts/churn_job.sh puntuar
scripts/churn_job.sh entrenar --archivar-legado
```

El script ejecuta `docker compose --profile jobs run --rm churn-job "$@"` desde
la raíz del repo y añade la salida a `logs/churn_job.log`. Conserva el código de
salida del job. Usa `-T` (sin TTY, apto para cron). La BD de MikroWisp se usa solo en lectura.

La imagen es la misma de `api` (`futuisp-analytics-api:local`, construida por el
servicio `api`); `churn-job` no tiene build propio. La imagen debe construirse
con `docker compose build api` antes del primer job.

Un lock (`flock -n` sobre `logs/.churn_job.lock`) evita solapes: `puntuar` y
`entrenar` no corren a la vez. Si hay otro job en curso, el script sale con
código 75 sin ejecutar nada.

## Límites

| Servicio    | CPU | RAM    |
|-------------|-----|--------|
| `api`       | 2   | 1536 MB |
| `churn-job` | 2   | 3 GB   |

El job fija `OMP_NUM_THREADS`, `POLARS_MAX_THREADS`, `OPENBLAS_NUM_THREADS` y
`MKL_NUM_THREADS` en 2, no expone puertos ni healthcheck y no se reinicia.

## Cron sugerido (NO instalado)

La lista de riesgo se basa en la foto del día 1 del mes (igual que las fotos de
entrenamiento), así que basta con un ciclo mensual:

```cron
0 4 1 * * /home/futuisp-analytics/futuisp-analytics/scripts/churn_job.sh entrenar
0 5 1 * * /home/futuisp-analytics/futuisp-analytics/scripts/churn_job.sh puntuar
```

- Día 1 a las 04:00, `entrenar`: si el modelo se promueve, puntúa automáticamente.
- Día 1 a las 05:00, `puntuar`: por si el modelo no se promovió, puntúa con el modelo actual.

`puntuar` usa siempre la población con la que se entrenó el modelo vigente;
solo avisa en el log si `--poblacion` o `--todos` la contradicen (y manda el modelo).

### Población (`--poblacion`)

| Valor | Quién entra |
|---|---|
| `estandar` | `diapago`=2 y `corteautomatico`=15, sin promesa de pago (`credito`) |
| `con_gracia` (defecto) | Cualquier plantilla, sin promesa de pago |
| `todos` | Sin filtro |

`--todos` se mantiene como alias de `--poblacion todos`; si llegan ambos, gana `--poblacion`.
El entrenamiento no filtra por `credito` (no hay historial); solo la foto de predicción
excluye las promesas de pago (salvo en `todos`). La metadata del modelo guarda `poblacion`
y `solo_estandar` (true solo si `estandar`); los modelos antiguos, sin `poblacion`, se leen
según su `solo_estandar`.

**Primer despliegue de esta regla:** el modelo en producción se entrenó con `estandar` y la
suspensión por días fijos. El primer `entrenar` tras desplegar estrena `con_gracia` y la
suspensión real. Ese primer `entrenar` evalúa el modelo con la regla nueva; si la puerta de
promoción lo rechaza, sigue vigente el modelo anterior (entrenado con la definición vieja de
pagos puntuales/tardíos) y el cron mensual reintenta. Revisar `logs/churn_job.log`.
Solo se conservan las 24 predicciones mensuales más recientes.

## Primer despliegue

Orden exacto:

1. `docker compose build api`
2. `scripts/churn_job.sh entrenar --archivar-legado`
3. Verificar `models/churn/metadata.json`, `models/churn/ACTUAL` y `models/churn/predicciones/`.
4. `docker compose up -d api` (recrea el contenedor con los límites de recursos).
5. Comprobar los endpoints de `/api/v1/ml/` (`model/info`, `predict/churn/batch`).

## Notas sobre el dataset

Las facturas anuladas de clientes retirados se excluyen del dataset
(impacto medido: 1,1 % de los retirados).

Una foto solo entra al entrenamiento cuando ya pasaron 60 días de horizonte más
15 días de margen por retiros registrados tarde.

## Leer metadata y predicciones

Endpoints (prefijo `/api/v1`):

- `GET /api/v1/ml/model/info`: modelo en uso.
- `GET /api/v1/ml/model/list`: versiones entrenadas.
- `GET /api/v1/ml/predict/churn/batch`: predicciones de todos los clientes.
- `GET /api/v1/ml/predict/churn/{usuario_id}`: predicción de un cliente.
- `POST /api/v1/ml/train/churn`: responde 410 (el entrenamiento ya no se hace por la API).

Artefactos en disco (volumen `./models:/app/models`):

- `models/churn/metadata.json`: lista de versiones con `metricas`, `baseline`, `regla_vieja`, `calidad`, `depuracion`, `filas_por_tramo`, `promovido` y `motivo`.
- `models/churn/ACTUAL`: versión en uso.
- `models/churn/<version>/modelo.joblib` y `dataset.parquet`.
- `models/churn/predicciones/<fecha>.parquet` y `models/churn/predicciones/ULTIMA` (puntero a la última puntuación).
- `models/legacy/`: modelo viejo archivado con `--archivar-legado`.

Las ejecuciones quedan en `logs/churn_job.log`.
