# Filtro de clientes estándar (`solo_estandar`) y correcciones del score

**Fecha:** 2026-12-17 · **Tamaño:** cambio pequeño-mediano

## Por qué
El score y el modelo de churn comparan a todos los clientes con la misma regla (corte el día 17).
Los clientes con fecha de pago especial o con promesa de pago (crédito) quedan castigados
injustamente: pagan "tarde" según la regla general, pero dentro de lo acordado.
El análisis debe comparar solo clientes que siguen la regla estándar.

## Qué es un "cliente estándar" (regla de dominio)
- Plantilla de facturación por defecto: `tblavisouser.diapago = 2` **y** `tblavisouser.corteautomatico = 15`
  (emite día 1, vence día 2, 16 días de gracia, corte el día 17). ~7.455 clientes.
- **Y** no tiene ninguna fila en la tabla `credito` (promesas de pago). MikroWisp borra las
  promesas cumplidas, así que en la práctica son las promesas vigentes (~184).

## Objetivos
1. Parámetro `solo_estandar: bool = True` en todos los endpoints de analytics
   (`payment-behavior`, `user/{id}/history`, `annual-analysis`, `top-users`, `global-ranking`,
   `global-stats`) y de ML (`train/churn`, `predict/churn/batch`).
   `solo_estandar=false` = comportamiento de todos los clientes.
2. La regla vive en un solo lugar del dominio (`domain/services/politica_cliente_estandar.py`)
   con constantes + fragmento SQL generado en infraestructura; ningún valor duplicado.
3. El filtro va en el SQL (no post-filtrado en Python) para que totales y porcentajes sean correctos.
4. Las claves de caché Redis incluyen `solo_estandar`.

## Correcciones del score (decisión de Claude, pedida por el usuario: "corrige lo que tengas que corregir")
- **Pago adelantado** (fecha de pago < emisión, 330 facturas): hoy cuenta 0 puntos → pasa a ÓPTIMO,
  tanto en `PeriodoClasificador` como en el SQL del ranking.
- **Factura sin pagar aún dentro del plazo** (hoy < emisión + corte + 1): hoy cuenta PENDIENTE (0 puntos)
  → se excluye del score (nuevo período `EN_PLAZO`, no suma al total). Aplica al ranking, historial y top-users.
- La regla de corte NO cambia: con `corteautomatico=15`, ACEPTABLE hasta el día 16, CRÍTICO desde el 17.

## No-objetivos / anti-objetivos
- Nunca escribir en la base de datos ni tocar el servicio del cliente. Todo es SELECT.
- No cambiar los pesos (100/75/40/0) ni los umbrales de riesgo.
- No cambiar la forma de las respuestas JSON (solo agregar `solo_estandar` en `filtros` donde ya existe).

## Enfoques considerados
- **A.** Filtro fijo siempre: simple, pero no permite ver a todos.
- **B. (elegido por el usuario)** Parámetro `solo_estandar` con default `true`.
- **C.** Filtrar en Python después de la query: totales incorrectos y lento. Descartado.

## Pruebas (TDD)
- Unit: política de cliente estándar, `PeriodoClasificador` (adelantado, en plazo, día 16/17).
- Unit: generación del fragmento SQL del filtro.
- Verificación final contra la réplica: conteos con y sin filtro, ranking y reentrenamiento de churn.

## Para el implementador
- Despliegue: el contenedor lleva 4 meses sin reconstruir; requiere `deploy.sh` + limpiar caché
  (se pide confirmación antes de desplegar).
