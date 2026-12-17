# Base del score unificada: reglas únicas, código por responsabilidad y ranking rápido

**Proyecto 1 de 3.** Proyecto 2: rehacer churn con predicción temporal real. Proyecto 3: métricas y observabilidad.

## Intención

El servicio puntúa a los clientes según cómo pagan sus facturas. Hoy las reglas de pago están copiadas en varios lugares, y el código mezcla responsabilidades: los endpoints repiten la lógica de caché y los casos de uso arman SQL a mano. El ranking global tarda unos 3,5 s por cada combinación de página, orden y filtro, y además tiene parámetros que se aceptan y se ignoran.

El usuario quiere un sistema confiable, estable, seguro, optimizado y organizado por módulos, con una clase o función por responsabilidad, sin código duplicado y con los bugs corregidos. Todo se hará con TDD.

## Hallazgos medidos (producción, 2026-12-17, solo lectura)

- Ranking sin caché: 3,3–4,0 s, 5.894 usuarios.
- Traer las 206k facturas crudas a Polars: 7,5 s + 1,9 s. Es peor, así que **la agregación se queda en SQL**.
- Reescrituras de la subconsulta de `operaciones`, con resultados idénticos:
  - Derivada filtrada por ACTIVO: 4,1 s.
  - Correlacionada: 13,3 s.
  - **La consulta actual es la más rápida.** No se pueden crear índices porque la BD es de solo lectura para nosotros.
- La caché del ranking es por página. Cada página, orden, filtro y `global-stats` repite la consulta de 3,5 s.

## Bugs e inconsistencias encontrados (se corrigen aquí)

1. **Doble conteo en el SQL del ranking.**
   - Situación: un cliente con `corteautomatico < 10` y un pago en días `corte+1..10`.
   - Qué pasa: el pago cuenta como OPTIMO (≤10) y también como CRITICO (`> corte AND <= 30`).
   - Cómo lo hace Python (`PeriodoClasificador`): devuelve OPTIMO, porque se evalúa en orden.
   - Consecuencia: con `solo_estandar=false` el ranking y el historial dan resultados distintos para el mismo cliente.
2. **`fecha_inicio` y `fecha_fin` del ranking se aceptan y se ignoran.**
   - La API los documenta y los devuelve en `filtros`, pero el SQL no los usa. Además, en el código hay una nota que explica que el filtro se quitó a propósito.
3. **Reglas de pago en tres sitios.**
   - `PeriodoClasificador`, en Python.
   - El CASE del ranking, en SQL.
   - El SQL de churn.
   - Los umbrales 10, 30 y el día de corte se repiten a mano, al igual que los pesos y niveles de riesgo (`ScoreCalculator`) y los contadores de `global-stats`.
4. **Cálculo de score fila por fila.** El ranking hace un bucle de Python sobre `to_dicts()`, a pesar de que ya tiene un DataFrame de Polars.
5. **Advertencias deprecadas.** `Query(regex=...)` y `Field(example=...)` generan unas 47 advertencias en los tests.

## Metas

1. **Una sola fuente de verdad para las reglas de pago.**
   - Un módulo de dominio con las constantes y la clasificación: día óptimo máximo 10, límite crítico 30, pesos 100/75/40/0 y umbrales de riesgo 90/70/50.
   - El SQL del ranking se **genera** desde esas constantes con un único CASE que asigna un periodo por factura. Así, el solapamiento del bug 1 es imposible por construcción.
2. **El ranking calcula una vez y sirve muchas veces.**
   - Un "snapshot" del ranking completo y puntuado se guarda en caché, con clave `solo_estandar` y `buscar`.
   - Paginación, orden, filtro por nivel y `global-stats` salen del snapshot sin ir a la BD.
   - Objetivo: snapshot frío alrededor de 3,5 s (una consulta) y cualquier página o estadística con snapshot caliente por debajo de 100 ms.
3. **Score y nivel de riesgo vectorizados en Polars**, con un test de paridad contra `ScoreCalculator` sobre muchas combinaciones.
4. **Se eliminan `fecha_inicio` y `fecha_fin` del ranking** (decisión del usuario, opción B). El score usa todo el historial del cliente, que es lo que el código ya hacía en la práctica.
   - Se quitan del endpoint, del caso de uso y del dict `filtros` de la respuesta.
   - FastAPI ignora los query params desconocidos, así que los clientes que aún los envíen no fallan.
5. **Código separado por responsabilidad (SOLID).**
   - Un helper único para pasar el resultado SQL a DataFrame (hoy hay 4 copias).
   - Un helper único para "leer caché o calcular y guardar", que reemplaza la lógica de caché copiada en los 6 endpoints.
   - Construcción de SQL separada de la orquestación del caso de uso.
   - Imports al inicio del módulo, no dentro de las funciones.
   - Corregir `regex`→`pattern` y `example`→`examples`.
6. **Respuestas de la API con la misma forma JSON.**
   - Cambian solo los valores que corrigen bugs: el doble conteo en clientes no estándar.
   - Excepción: `filtros.fecha_inicio` y `filtros.fecha_fin` desaparecen.

## No-metas

- Rust o extensiones nativas. Lo lento es la BD, y Polars ya está escrito en Rust.
- Cambiar el modelo de churn o su SQL de features. Eso es el proyecto 2, que lo reescribe.
- Métricas y observabilidad. Eso es el proyecto 3.
- Índices o cualquier escritura en la BD.

## Anti-metas (fallaría aunque funcione)

- Cambiar los nombres o la estructura de los campos JSON que consume el frontend.
- Que el ranking y el historial vuelvan a dar distinto periodo para la misma factura.
- Cualquier escritura en la BD de MikroWisp.
- Que la caché sirva datos de un filtro a otro: cada combinación de `solo_estandar` y `buscar` tiene su propio snapshot.

## Enfoques considerados

- **A. Clasificar en Polars, trayendo las filas crudas.** Es una sola implementación, pero tarda 9,4 s según lo medido. Descartado.
- **B. Mantener el SQL a mano y añadir tests.** No elimina la duplicación. Descartado.
- **C. (Elegido) Generar el SQL desde las constantes de dominio, más un snapshot en caché.**
  - Mantiene la velocidad del SQL y una sola definición de las reglas.
  - La paridad Python↔SQL se verifica con un test de integración contra la BD, que se salta si no hay BD.

## Decisiones de construcción (mis llamadas)

- **Periodo como columna.** El CASE generado devuelve el periodo por factura en una subconsulta, y la consulta externa cuenta por periodo con `SUM(periodo = 'OPTIMO')`, etc.
  - Las facturas EN_PLAZO se siguen excluyendo como hoy: sin pago, no pagadas y con `DATEDIFF(CURDATE(), emitido) <= corteautomatico`.
  - El comportamiento de `dias_mora_promedio` no cambia.
- **Snapshot en Redis.**
  - Clave `ranking:snapshot:...:std{0|1}`, TTL 300 s, igual que hoy.
  - `/cache/clear` también lo borra.
  - Si Redis no está disponible, se calcula en cada petición; es el comportamiento actual.
- **Ubicación del código.**
  - `ScoreCalculator` y `PeriodoClasificador` consumen las constantes del nuevo módulo de reglas.
  - La expresión Polars vive en `application`, porque el dominio no depende de Polars.
- **Verificación final.** Comparar la salida vieja y la nueva contra producción, en solo lectura:
  - `global-stats` std1: idéntico.
  - `global-stats` std0: difiere solo en los clientes con corte < 10, y se documenta cuántos.
  - Historial de una muestra de clientes: idéntico.

## Aclaraciones tras la revisión del builder (mis llamadas)

- **Precedencia.** `PeriodoClasificador` (Python) es la fuente de verdad, y el SQL se ajusta a él. El orden de evaluación es:
  1. Si el pago fue en el día 10 o antes, es OPTIMO.
  2. Si fue en el día del corte o antes, es ACEPTABLE.
  3. Si fue en el día 30 o antes, es CRITICO.
  4. Si no, es PENDIENTE.

  Con corte < 11, el rango ACEPTABLE queda vacío y no pasa nada. En producción hay 17 clientes activos con corte = 7.
- **Corte ausente.** Si `corteautomatico` es NULL, se usa 15 (`DIAS_CORTE` de `PoliticaClienteEstandar`) tanto en Python como en SQL.
  - Hoy no hay ningún caso: 0 clientes activos sin `tblavisouser`.
  - Antes, Python lanzaba una excepción y el SQL perdía la factura.
- **Desempate estable.** Se ordena por `score` y después por `usuario_id` ascendente.
- **`global-stats`.** Sale del snapshot sin filtros (sin `buscar`), con TTL de 300 s. Se dejan de escribir las claves por página `ranking:{pagina}...` y la clave `global:stats`.
- **Snapshot.**
  - Se guarda en Redis como JSON (alrededor de 5,9k filas). Si la carga del JSON incumple el objetivo de 100 ms, se mide y se reporta, sin bloquear.
  - Las peticiones frías concurrentes se serializan con un `asyncio.Lock` por clave dentro de cada worker. Hay 2 workers de uvicorn, así que como mucho habrá 2 cálculos simultáneos.
- **`/cache/clear`.** Sigue usando `metricas:*` por defecto, y sus claves no cambian. Las claves del snapshot empiezan por `ranking:snapshot:`, así que se borran con `pattern=ranking:*`. La docstring lo documenta.

## Lo que queda al implementador

Nombres internos de los módulos y funciones auxiliares, siempre que respeten la separación de capas: domain no importa infrastructure ni Polars, y application no importa FastAPI.
