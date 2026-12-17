#!/bin/bash
#
# Script de despliegue para FUTUISP Analytics
# Uso: ./deploy.sh
#
# Reconstruye solo el servicio API sin afectar Redis
#

set -e  # Salir si hay error

echo "=========================================="
echo "🚀 DEPLOY FUTUISP ANALYTICS"
echo "=========================================="

# Colores
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

# 1. Verificar que estamos en el directorio correcto
if [ ! -f "docker-compose.yml" ]; then
    echo -e "${RED}❌ Error: docker-compose.yml no encontrado${NC}"
    echo "Ejecuta este script desde el directorio raíz del proyecto"
    exit 1
fi

# 2. Verificar que .env.production existe
if [ ! -f ".env.production" ]; then
    echo -e "${RED}❌ Error: .env.production no encontrado${NC}"
    exit 1
fi

echo -e "${YELLOW}📦 Deteniendo servicio API...${NC}"
docker compose stop api

echo -e "${YELLOW}🗑️  Eliminando contenedor API antiguo...${NC}"
docker compose rm -f api
uv pip compile pyproject.toml -o requirements.txt

echo -e "${YELLOW}🔨 Reconstruyendo imagen (sin cache)...${NC}"
docker compose build --no-cache api

echo -e "${YELLOW}🚀 Levantando servicio API...${NC}"
docker compose up -d api

echo ""
echo -e "${GREEN}✅ Deploy completado${NC}"
echo ""

# 3. Mostrar logs en tiempo real
echo -e "${YELLOW}📋 Logs del servicio (Ctrl+C para salir):${NC}"
echo ""
docker compose logs -f api