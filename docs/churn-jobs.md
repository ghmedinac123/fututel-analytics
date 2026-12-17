# Churn: jobs y cron sugerido

El churn se calcula fuera de la API, en el servicio aislado `churn-job`
(perfil `jobs` de Docker Compose). La API solo lee las predicciones ya
calculadas.

## Jobs

- `puntuar`: puntúa la base actual con el modelo promovido y escribe las predicciones.
- `entrenar`: entrena el modelo, lo compara con la línea base y lo promueve solo si pasa la puerta. Tras promover, puntúa automáticamente.

Opciones: `--todos`, `--optuna N`, `--archivar-legado`, `--models-dir PATH`.

## Comando

```bash
scripts/churn_job.sh puntuar
scripts/churn_job.sh entrenar --archivar-legado
```

El script ejecuta `docker compose --profile jobs run --rm churn-job "$@"` desde
la raíz del repo y añade la salida a `logs/churn_job.log`. Conserva el código de
salida del job. La BD de MikroWisp se usa solo en lectura.

La imagen es la misma de `api` (`futuisp-analytics-api:local`, construida por el
servicio `api`); `churn-job` no tiene build propio. Construye la imagen antes de
lanzar el job.

## Límites

| Servicio    | CPU | RAM    |
|-------------|-----|--------|
| `api`       | 2   | 1536 MB |
| `churn-job` | 2   | 3 GB   |

El job fija `OMP_NUM_THREADS`, `POLARS_MAX_THREADS`, `OPENBLAS_NUM_THREADS` y
`MKL_NUM_THREADS` en 2, no expone puertos ni healthcheck y no se reinicia.

## Cron sugerido (NO instalado)

```cron
0 5 * * * /home/futuisp-analytics/futuisp-analytics/scripts/churn_job.sh puntuar
0 4 1 * * /home/futuisp-analytics/futuisp-analytics/scripts/churn_job.sh entrenar
```

## Leer metadata y predicciones

Los artefactos están en `models/` (volumen `./models:/app/models`). Consulta la
metadata del modelo activo en `GET /ml/model/info` y las predicciones en
`POST /ml/predict/churn/batch`; los archivos subyacentes (metadata y
predicciones) se encuentran en el directorio de modelos. Las ejecuciones
quedan en `logs/churn_job.log`.
