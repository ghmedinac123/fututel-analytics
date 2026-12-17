# Task 10 reporte
Estado: DONE_WITH_CONCERNS.
- docker-compose.yml: api con cpus 2 / mem_limit 1536m e `image: futuisp-analytics-api:local`; nuevo `churn-job` (perfil jobs, misma imagen sin build, pull_policy never, sin container_name/ports, restart no, 2 CPU, 3g, hilos=2, healthcheck disable, depends_on redis healthy, volúmenes models y logs).
- Dockerfile: quitado `COPY models/`; mkdir /app/models /app/logs antes del chown -R.
- scripts/churn_job.sh (+x), docs/churn-jobs.md, enlace en README.
- Validado: docker compose config (con y sin perfil), bash -n, pytest -q -W error: 196 passed.
Concerns: churn-job no tiene build propio; hay que construir la imagen via `docker compose build api` antes del primer job. depends_on redis hace que `run` levante redis si está caído (ya corre en prod).
