# Pendiente: variables de señal ONU para el modelo de churn

**Estado:** documentado para una sesión futura. No forma parte del proyecto 2.

## Por qué todavía no

Datos medidos el 2026-12-17 en producción, en solo lectura:

- **Historial de señal.** `olt_onu_history` solo tiene datos **desde 2026-09-17**. Es una retención móvil de unos 90 días, con unas 400k filas diarias (29,5 M en total). Índices disponibles: `(onu_id, recorded_at)` y `recorded_at`.
- **Clientes con ONU.** El 85 % de los clientes activos (5.294 de 6.251) tienen ONU en `olt_onus.usuario_id`.
- **Retirados.** Solo **8 retirados** conservan su ONU asociada. Al retirarse, la ONU se desasocia o pasa a `olt_onus_depuradas`, donde 1.540 filas tienen `usuario_id` y `depurada_en`.
- **Consecuencia.** El modelo de churn entrena con fotos mensuales cuyo horizonte de 60 días ya terminó. Con 3 meses de historial no hay ninguna foto completa con señal ONU, y casi ningún retirado la tiene asociada. Meterla hoy sesgaría el modelo.

## Advertencia importante

MikroWisp **borra** la historia de señal de más de unos 90 días. Si nadie la guarda, dentro de 6 meses seguirá habiendo solo 90 días y nunca se podrá entrenar con ella.

## Plan recomendado (para esa sesión)

1. **Captura diaria propia**, que puede ir en el job `puntuar` del proyecto 2.
   - Para cada cliente con ONU, guardar un resumen:
     - `rx_power` promedio y mínimo en 24 h y 7 d;
     - porcentaje del tiempo offline;
     - número de caídas en 7 d (`olt_onu_events`);
     - temperatura y voltaje anómalos.
   - Destino: `models/features/onu/<fecha>.parquet`, en nuestro volumen, nunca en la BD de MikroWisp.
   - Consultar solo con el índice `(onu_id, recorded_at)` y con ventanas de tiempo acotadas.
   - Para la asociación histórica ONU↔cliente, usar también `olt_onus_depuradas.usuario_id` y `depurada_en`.
2. **Activación automática por cobertura.** El constructor del dataset incluye las variables ONU solo si cumplen dos condiciones:
   - hay al menos 6 fotos con horizonte completo cubiertas por la captura;
   - la cobertura de clientes es de al menos el 70 %.

   La puerta de calidad (modelo ≥ línea base, y ahora también ≥ modelo sin ONU) decide si se promueve.
3. **Uso informativo inmediato.** Mostrar en la predicción de cada cliente su señal actual (por ejemplo, "señal baja −27 dBm, 3 caídas en 7 días") como dato para cartera y soporte, fuera del modelo.

## Señales a evaluar cuando haya datos

- Potencia `rx_power` baja (< −27 dBm) o que se degrada en el tiempo.
- Número de caídas y tiempo offline.
- Tickets de soporte combinados con mala señal: un cliente insatisfecho con servicio malo.
