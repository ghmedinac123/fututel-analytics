#!/bin/bash
#
# Limpia la caché de Redis
# Uso: ./clear-cache.sh [opción]
#
# Opciones:
#   all    - Borra TODA la caché (FLUSHALL)
#   db     - Borra solo la DB actual (FLUSHDB)
#   stats  - Muestra estadísticas de Redis
#

set -e

# Colores
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

# Verificar que Redis esté corriendo
if ! docker compose ps redis | grep -q "Up"; then
    echo -e "${RED}❌ Redis no está corriendo${NC}"
    echo "Ejecuta: docker compose up -d redis"
    exit 1
fi

# Función para borrar toda la caché
flush_all() {
    echo -e "${YELLOW}⚠️  ADVERTENCIA: Se borrará TODA la caché de Redis${NC}"
    read -p "¿Continuar? (y/n): " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo -e "${BLUE}🗑️  Ejecutando FLUSHALL...${NC}"
        docker compose exec redis redis-cli FLUSHALL
        echo -e "${GREEN}✅ Caché limpiada completamente${NC}"
    else
        echo "Operación cancelada"
    fi
}

# Función para borrar solo DB actual
flush_db() {
    echo -e "${YELLOW}⚠️  Se borrará la base de datos actual (DB 0)${NC}"
    read -p "¿Continuar? (y/n): " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo -e "${BLUE}🗑️  Ejecutando FLUSHDB...${NC}"
        docker compose exec redis redis-cli FLUSHDB
        echo -e "${GREEN}✅ Base de datos limpiada${NC}"
    else
        echo "Operación cancelada"
    fi
}

# Función para mostrar estadísticas
show_stats() {
    echo -e "${BLUE}📊 Estadísticas de Redis:${NC}"
    echo ""
    
    # Info general
    echo -e "${YELLOW}📦 Memoria usada:${NC}"
    docker compose exec redis redis-cli INFO memory | grep "used_memory_human"
    
    echo ""
    echo -e "${YELLOW}🔢 Número de keys:${NC}"
    docker compose exec redis redis-cli DBSIZE
    
    echo ""
    echo -e "${YELLOW}💾 Clientes conectados:${NC}"
    docker compose exec redis redis-cli INFO clients | grep "connected_clients"
    
    echo ""
    echo -e "${YELLOW}⚡ Comandos procesados:${NC}"
    docker compose exec redis redis-cli INFO stats | grep "total_commands_processed"
}

# Menú principal
case "${1:-menu}" in
    all)
        flush_all
        ;;
    db)
        flush_db
        ;;
    stats)
        show_stats
        ;;
    menu|*)
        echo "=========================================="
        echo "🗑️  LIMPIEZA DE CACHÉ REDIS"
        echo "=========================================="
        echo ""
        echo "Opciones:"
        echo "  1) Limpiar TODA la caché (FLUSHALL)"
        echo "  2) Limpiar DB actual (FLUSHDB)"
        echo "  3) Ver estadísticas"
        echo "  4) Salir"
        echo ""
        read -p "Selecciona opción [1-4]: " -n 1 -r
        echo ""
        
        case $REPLY in
            1)
                flush_all
                ;;
            2)
                flush_db
                ;;
            3)
                show_stats
                ;;
            4)
                echo "Saliendo..."
                exit 0
                ;;
            *)
                echo -e "${RED}Opción inválida${NC}"
                exit 1
                ;;
        esac
        ;;
esac