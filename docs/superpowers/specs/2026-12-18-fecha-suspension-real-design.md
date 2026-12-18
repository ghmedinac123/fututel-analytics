# Fecha de suspensión real por cliente — diseño

**Fecha:** 2026-12-18 · **Estado:** aprobado en conversación; pendiente de revisión del documento.

## Intención

El usuario quiere que el score de pago y el churn midan a cada cliente contra **su fecha de suspensión real**, leída de la base de datos por cliente y sin valores quemados. Así se pueden incluir por defecto los clientes con días de gracia especiales, que hoy quedan fuera.

Lo normal es que al cliente se le suspenda el día 17 si no ha pagado. Algunos tienen más días de gracia (los suspenden entre el día 18 y el 29) y hoy el score los castiga uno o dos días antes de lo real.

## Hechos medidos (réplica, solo lectura, 2026-12-17/18)

**Cómo se factura y se suspende**
- Las facturas se emiten el día 1 (`facturas.emitido`) y vencen el día de pago del cliente (`facturas.vencimiento`: el día 2 en 37.616 facturas desde junio y el día 3 en 1.116).
- Suspensión real = vencimiento + `tblavisouser.corteautomatico`. Para el estándar es 2 + 15 = día 17. Las suspensiones reales lo confirman: de las registradas desde junio para clientes estándar, 1.059 fueron el día 17.

**Clientes activos por plantilla**

| Plantilla | Clientes activos |
|---|---|
| Estándar: `diapago`=2 y `corteautomatico`=15 | 5.866 |
| `diapago`=3 con corte entre 15 y 26 | ~190 |
| `diapago`=10 con corte 7 | 15 |
| Con promesa de pago (`credito`) | 211 |

**Datos que no sirven o no existen**
- `tblemision` no existe.
- `tblavisouser.fecha_corte_fija` está vacía en todos los clientes.
- Las filas de `credito` se borran al cumplirse la promesa, así que no hay historial.

**Calidad del vencimiento.** El 1,8 % de las facturas (996 de 55.428 del último año) tiene `vencimiento` nulo, anterior a la emisión o más de 31 días después.

**Simulación de la regla nueva** sobre el último año, con el pago comparado por fecha y sin hora:

| Grupo | Facturas | Clientes | Facturas que cambian de período |
|---|---|---|---|
| Estándar | 51.619 | 5.475 | 267 (0,5 %) |
| Gracia especial | 1.906 | 185 | 267 |

- En el estándar, 251 de esos cambios son CRÍTICO → ACEPTABLE: facturas que vencían el día 3, así que se suspendían el 18, y se pagaron el 17.
- En gracia especial, 247 son CRÍTICO → ACEPTABLE, es decir, castigos injustos que se corrigen.

## Objetivos

1. Que haya **una sola regla**, en el dominio, para clasificar el pago de una factura contra su fecha de suspensión real. La usan el ranking (SQL), las métricas, el historial y el top (repositorio), y el churn (Polars).
2. **Incluir por defecto** a los clientes con gracia especial en el score y en el churn.
3. Leer todo de la BD por cliente y por factura, sin constantes de calendario quemadas. Solo quedan como valores de respaldo documentados el día de pago 2 y el corte 15, para cuando el dato falta.

## No-objetivos

- Cambiar los pesos (100/75/40/0) o los umbrales de riesgo del score.
- Reconstruir el historial de promesas de pago.
- Variables de ONU (aplazadas).
- Escribir en la BD de MikroWisp, que sigue siendo solo lectura.

## Anti-objetivos (fracaso aunque "funcione")

- Que el SQL, el dominio y el churn clasifiquen distinto una misma factura.
- Que el score de los clientes estándar se mueva más allá de los cambios medidos (~0,5 % de las facturas, todos explicados por la fecha de vencimiento real).
- Que la API cambie su contrato de forma que rompa al frontend actual.

## Enfoque elegido

El usuario eligió medir contra la fecha real (vencimiento de la factura + gracia del cliente) e incluir por defecto a los clientes con gracia especial.

**Alternativas descartadas**
- Seguir contando desde la emisión y sumar `diapago`: es una aproximación de la misma fecha, pero falla cuando el vencimiento real difiere del día de pago.
- Usar la fecha real de suspensión de `tblavisouser.fecha_suspendido`: solo guarda la última suspensión, no una por factura.

## La regla (dominio, única fuente de verdad)

**Fecha de suspensión de una factura**

`suspension = vencimiento_efectivo + corte_efectivo`

- `vencimiento_efectivo` es `facturas.vencimiento` si es válido: no nulo, mayor o igual que `emitido` y como mucho `emitido` + 31 días.
- Si no es válido, se usa el **día `diapago` del mes de emisión**. Si ese día cae antes de `emitido`, se usa `emitido`.
- Si `diapago` es nulo, se toma 2.
- `corte_efectivo` es `tblavisouser.corteautomatico`, o 15 si es nulo.

**Período del pago.** `fp` es la fecha del primer pago cobrado, solo la fecha sin la hora.

| Período | Condición | Puntos |
|---|---|---|
| ÓPTIMO | `fp ≤ emitido + 10` y `fp < suspension` | 100 |
| ACEPTABLE | `fp < suspension` | 75 |
| CRÍTICO | `suspension ≤ fp ≤ suspension + 14` | 40 |
| PENDIENTE | `fp > suspension + 14`, o sin pago y `hoy ≥ suspension` | 0 |
| EN_PLAZO (no cuenta) | Sin pago y `hoy < suspension` | — |

Para el estándar (emisión el día 1, vencimiento el 2, suspensión el 17) los períodos son los mismos de hoy:

| Período | Días del mes |
|---|---|
| ÓPTIMO | 1 al 11 |
| ACEPTABLE | 12 al 16 |
| CRÍTICO | 17 al 31 |

**Días de mora.** Es `fp − suspension + 1` cuando `fp ≥ suspension`, y 0 en otro caso. Para el estándar equivale a la fórmula actual.

**Factura vencida en el churn.** Una factura está vencida en la foto `T` si sigue sin pagar y `T ≥ suspension`. Para el estándar equivale a la regla actual `edad ≥ corte + 1`.

**Las tres implementaciones**
- **Dominio (Python):** es la referencia.
- **SQL:** se genera desde las constantes del dominio, como hoy hace `sql_periodo`.
- **Polars:** la usa el churn.

Pruebas de paridad: el dominio y Polars se comparan sobre casos generados. El SQL se valida contra la simulación real de arriba en la verificación final.

## Población

El parámetro nuevo `poblacion` admite tres valores:

| Valor | Quién entra |
|---|---|
| `estandar` | Plantilla `diapago`=2 y `corteautomatico`=15, sin promesa de pago |
| `con_gracia` (**por defecto**) | Cualquier plantilla, sin promesa de pago |
| `todos` | Todos. Las promesas de pago se evalúan con su plantilla e ignoran la promesa, porque no hay historial |

**Compatibilidad**
- El parámetro actual `solo_estandar` se mantiene como alias obsoleto: `true` equivale a `estandar` y `false` a `todos`.
- Si se envía `poblacion`, gana `poblacion`.
- Si no se envía ninguno, se usa `con_gracia`.

**Por qué las promesas de pago quedan fuera por defecto.** Una promesa mueve la suspensión a `credito.fecha_limite`, pero MikroWisp borra las cumplidas. Sin ese historial no se puede medir con justicia.

**Claves de caché (Redis).** Incluyen la población (`pob:<valor>`), así que no se mezclan con las claves viejas `std0`/`std1`.

**Churn**
- El job y el CLI aceptan `--poblacion` (por defecto `con_gracia`). `--todos` se mantiene como alias de `todos`.
- La metadata del modelo guarda `poblacion`. La puntuación usa la del modelo, igual que hoy con `solo_estandar`.
- Hay que reentrenar tras el despliegue, que es la primera ejecución con la regla nueva.

## Superficies que cambian

- **Dominio:**
  - `reglas_pago.py` (fecha de suspensión y período por fechas);
  - `periodo_clasificador.py`;
  - `politica_cliente_estandar.py`, más una política de población.
- **SQL:**
  - `sql_periodo.py`;
  - `queries/ranking.py`, que ahora lee `f.vencimiento` y `av.diapago`;
  - `filtro_cliente_estandar.py`, con el filtro por población.
- **Repositorio de facturas:** métricas del mes, análisis anual, historial y top. `fecha_corte_real` pasa a ser la suspensión real.
- **Churn:**
  - `hechos_churn.py` extrae `vencimiento`;
  - `hechos.py` (esquema);
  - `variables.py`, con la factura vencida y los pagos tardíos por suspensión;
  - `dataset.py` (población);
  - `jobs.py`, `cli/churn.py` y la metadata.
- **API:** el parámetro `poblacion` en los endpoints de analytics y ML, los textos de descripción de los períodos y las claves de caché.

## Verificación final (datos reales, solo lectura)

- **Ranking estándar:** se comparan los contadores por período, viejo frente a nuevo. Los cambios deben coincidir con la simulación: unas 267 facturas, sobre todo CRÍTICO → ACEPTABLE.
- **Ranking `con_gracia`:** deben aparecer ~185–200 clientes más que en el estándar.
- **Churn:** se reentrena con `con_gracia` y se comparan las métricas con el modelo actual. La puerta de promoción decide.
- **Rendimiento:** los tiempos del ranking en frío no deben empeorar más de un 20 %.

## Lo que queda al constructor

- Los nombres internos.
- Cómo compartir la regla entre el SQL y Polars sin duplicar constantes.
- La forma exacta de las pruebas de paridad.

## Aclaraciones tras la revisión del constructor (decisiones mías, revisables)

1. **Puerta del churn.** Si la puerta rechaza el modelo `con_gracia`, se queda el modelo vigente y sus predicciones, como ya hace el job: `ACTUAL` solo cambia al promover. Se informa al usuario. No se cae automáticamente a `estandar`.
2. **Modelo viejo.**
   - Si la metadata no trae `poblacion`, se traduce desde `solo_estandar`: `true` pasa a `estandar` y `false` a `todos`.
   - El despliegue reentrena enseguida. Hasta entonces, el modelo vigente puntúa con las variables nuevas. Para el estándar la diferencia es mínima (~0,5 % de facturas cambia de período) y se acepta.
3. **Promesas en el entrenamiento.** El entrenamiento del churn sigue sin filtrar por `credito`, porque no hay historial y filtrar por el `credito` de hoy metería información del futuro. Solo la predicción, y el score con `con_gracia` o `estandar`, excluyen a quien tiene promesa hoy.
4. **"Pagado".** Se mantiene exactamente la semántica actual: `fp = DATE(MIN(operaciones.fecha_pago))` con `cobrado > 0`, por factura. Siguen igual los filtros actuales de anuladas, `total > 0` y el tratamiento de `estado = 'pagado'` sin fila de pago. La única novedad es que se compara por fecha, sin hora, en las tres implementaciones.
5. **Plantilla actual para el historial.** `diapago` y `corteautomatico` son los del cliente hoy y se aplican a su historial. Es la misma aproximación que existe hoy: la BD no guarda los cambios de plantilla.
6. **Contrato de la API.**
   - Las respuestas que hoy devuelven `solo_estandar` lo conservan (`true` solo si `poblacion = estandar`) y añaden `poblacion`.
   - `ml/model/info` expone ambos.
   - El mensaje 404 del historial pasa a decir "Use poblacion=todos para verlo".
7. **Vencimientos de respaldo.** No se marcan en el score. En el churn, `depurar` cuenta cuántas facturas usaron el vencimiento de respaldo, en el reporte de depuración.
8. **ÓPTIMO.** La franja de 10 días desde la emisión es una política de negocio (`DIA_OPTIMO_MAX`), no un dato del cliente. Se mantiene, siempre acotada por `fp < suspension`.
9. **Aceptación contra la simulación.** Es una verificación manual con datos reales. Los cambios del estándar deben estar dentro de ±10 % de los 267 medidos y ser casi todos CRÍTICO → ACEPTABLE.
10. **"Hoy".**
    - En SQL se usa `CURDATE()`, como hoy.
    - En Python, la fecha que recibe el caso de uso o el job. El contenedor está en `America/Bogota`.
11. **Caché.** Las claves viejas `std0`/`std1` caducan solas (TTL del snapshot: 300 s). No hace falta purgarlas.
12. **Alcance de la API.** Todos los endpoints que hoy reciben `solo_estandar` reciben `poblacion`: métricas del mes, historial, análisis anual, top, ranking, estadísticas y los de ML.

## Decisión del usuario sobre los períodos (2026-12-18, regla final)

Esta regla **sustituye** a la tabla de "La regla". Con `d` = días entre la emisión y el pago, y `s` = días entre la emisión y la suspensión:

| Período | Regla | Estándar (emite el día 1 y suspende el 17) |
|---|---|---|
| ÓPTIMO (100) | `d < 10` y `d ≤ s`: del día de emisión al día 10, o por adelantado | Días 1 a 10 |
| ACEPTABLE (75) | `d ≤ s`: del día 11 hasta el día de suspensión incluido, porque todavía no lo han cortado | Días 11 a 17 |
| CRÍTICO (40) | `d ≤ s + 14`: después de la suspensión | Días 18 a 31 |
| PENDIENTE (0) | Más tarde, o sin pago pasada la suspensión | — |

**Otras reglas que se ajustan**
- EN_PLAZO (no cuenta): sin pago y `hoy ≤ día de suspensión`.
- Mora: `max(d − s, 0)`.
- Vencida en el churn: sin pago y `T − emitido > s`.

**Impacto medido** (simulación, último año, clientes estándar): cambian 6.456 de 51.635 facturas (12,5 %).
- ÓPTIMO → ACEPTABLE: 4.364 facturas pagadas el día 11.
- CRÍTICO → ACEPTABLE: 2.086 facturas pagadas el día 17.

El score de quien paga el día 11 baja y el de quien paga el día de su corte sube. Lo decidió el usuario a sabiendas.
