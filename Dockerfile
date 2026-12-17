# ============================================
# STAGE 1: Builder (instala dependencias)
# ============================================
FROM python:3.12-slim AS builder

WORKDIR /build

# Dependencias de compilación (solo para este stage)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    default-libmysqlclient-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Crear virtualenv aislado
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Instalar dependencias Python
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt


# ============================================
# STAGE 2: Production (imagen final limpia)
# ============================================
FROM python:3.12-slim AS production

WORKDIR /app

# Solo runtime libraries (NO gcc, NO dev headers)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    default-mysql-client \
    tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Copiar virtualenv desde builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copiar solo código necesario (NO tests, NO .git, NO .venv local)
COPY src/ ./src/

# Variables de entorno
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=America/Bogota

# Usuario no-root (seguridad)
RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /app/models /app/logs && \
    chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')" || exit 1

CMD ["uvicorn", "futuisp_analytics.interfaces.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]