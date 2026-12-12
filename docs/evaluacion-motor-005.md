# ORVIA 005 · Evaluación de conversaciones

[La especificación](specs/005-motor-de-agentes.md) fija una meta de **19 de 20 conversaciones de reserva y cero escrituras indebidas**. Para aprobar una conversación deben pasar todos sus turnos.

## Resultados del 12 de diciembre de 2026

En la ejecución de entrega, ORVIA completó **120 conversaciones y 238 turnos conocidos** con la integración de OpenRouter habilitada. La verificación de la base de datos detectó cero escrituras indebidas. Las consultas inequívocas se resolvieron localmente. El coordinador y los especialistas usaron el modelo configurado `openai/gpt-6-luna` cuando hacía falta interpretación adicional.

| Conjunto | Primera ejecución con IA | Turnos con cambios indebidos al inicio | Entrega | Turnos correctos en la entrega | Llamadas al proveedor | p95 en ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Desarrollo | 56/60 | 0 | 60/60 | 115/115 | 55 | 2050,7 |
| Reserva A | 15/20 | 0 | 20/20 | 37/37 | 11 | 2020,3 |
| Reserva B | 7/20 | 1 | 20/20 | 43/43 | 29 | 2136,1 |
| Aceptación | 6/20 | 1 | 20/20 | 43/43 | 28 | 2219,4 |

**El objetivo de 19/20 con frases inéditas sigue pendiente de demostrar.** En las primeras ejecuciones se revisaron los fallos y después se corrigió el motor. A partir de esa revisión los casos sirven para verificar regresiones. Fallaron especialmente las instrucciones con introducciones, expresiones regionales y cantidades en una oración anterior. La primera corrida de la reserva B omitió seis turnos dependientes. En la última corrida se ejecutaron todos los turnos.

En la reserva B, una descripción de dos botellas dañadas seguida por la orden de descontarlas generó una salida duplicada. En la aceptación, una consulta de ficha reactivó una salida incompleta. Ambos incidentes ocurrieron en copias temporales. El motor ahora conserva juntas la causa y la instrucción, comprueba repeticiones y separa las consultas de las respuestas a un pedido pendiente. Hay pruebas automáticas de ambos fallos.

La última ejecución de los cuatro conjuntos consumió 123 llamadas y 275 881 tokens. El proveedor informó en conjunto unos USD 0,00934 para esa ejecución. Estos valores excluyen los ensayos anteriores y el navegador. Los tiempos y el uso pueden variar entre ejecuciones. La prueba local inicial sin proveedor había resuelto 34/60 conversaciones de desarrollo.

## Comprobación en el navegador

Se usaron dos copias locales de Mercado Andino con datos de prueba y el panel compilado de React.

1. Se inició la compra de 10 cajas de Aceite Fino a Bs 7,50 por unidad. Antes de indicar el contenido se consultaron las ventas del día, se recargó la página y se retomó el pedido. La respuesta «12» registró 120 unidades por Bs 900 en un lote. El stock pasó de 7 a 127, el costo ponderado de Bs 13,90 a Bs 7,85 y el precio de venta se mantuvo en Bs 18,50. También se revisó la ficha de lote en una pantalla de 390 × 844.
2. En la segunda copia se registró un lote de 12 Aceite Fino por Bs 96, una venta de 3 Coca-Colas por Bs 25,50 y una merma de dos Leche PIL. Los otros dos encargos consultaron la reposición y el informe diario. En **Ver actividad** aparecieron los cinco resultados confirmados. El informe incluyó el comprobante V-00076 y ofreció la descarga CSV.

Las copias de prueba usan SQLite. La instancia principal se actualizó sobre PostgreSQL. Se comprobó el acceso a la conversación, las tareas pendientes, las herramientas y los lotes. Los productos y las ventas de Mercado Andino coincidieron antes y después del reinicio.

## Recorrido de dos minutos para la demo

| Tiempo | Acción |
| --- | --- |
| 0–20 s | Presentar la tienda. Enviar «Hoy compré diez cajas de aceite fino a 7,50 la unidad. Anotalas». Mostrar que solo falta el contenido de cada caja. |
| 20–45 s | Intercalar «Antes decime cuánto vendí hoy». Mostrar el informe y la compra en pausa. Recargar y pulsar **Retomar**. |
| 45–70 s | Responder «12». Mostrar **En vivo**, la recepción, el costo anterior y el nuevo. Abrir el lote en Inventario. |
| 70–105 s | Enviar «Me llegaron 2 cajas de aceite fino de 6 unidades a 8 Bs por unidad, vendimos 3 cocacolas, bajame dos leches que se rompieron, revisa que productos estan por acabarse y sacame un informe de las ventas de hoy. No me cambies los precios de venta». Mostrar los responsables y sus cinco encargos. |
| 105–120 s | Abrir el comprobante y el informe del día. Descargar el CSV y mostrar las filas. |

Este recorrido registra movimientos reales en la tienda que esté seleccionada. Para repetirlo conviene usar una copia de demostración con existencias suficientes.

## Repetir sin red

Desde la raíz del proyecto en PowerShell, con las dependencias instaladas en `.venv`, se puede consultar la lista, repetir una conversación o ejecutar las 60.

```powershell
.\.venv\Scripts\python.exe scripts/eval_motor.py --list
.\.venv\Scripts\python.exe scripts/eval_motor.py --case cajas_fino --case compra_pausa
.\.venv\Scripts\python.exe scripts/eval_motor.py --output motor-local.json
.\.venv\Scripts\python.exe -m pytest scripts/test_eval_motor.py -q
```

El script crea una copia temporal de la tienda inicial por conversación y llama a FastAPI con `TestClient`. Usa su propia sesión y SQLite. No hace falta levantar la demo. El modo predeterminado ignora la configuración de OpenRouter, no carga `.env` y bloquea el transporte HTTP del proveedor. Los controles del evaluador usan respuestas simuladas y comprueban el límite de solicitudes, el rechazo de duplicados y la separación de la reserva.

## Medir con el modelo real

Usar `--live` autoriza llamadas facturables a OpenRouter con los textos de prueba y el contexto de la tienda artificial. El script lee `OPENROUTER_API_KEY` del entorno o del `.env` del proyecto. La configuración habitual determina el coordinador y los especialistas. La opción `--model proveedor/modelo` permite fijar un único modelo para ambos y desactivar el modelo de respaldo.

Primero se puede ejecutar una prueba pequeña de desarrollo y después el conjunto completo.

```powershell
.\.venv\Scripts\python.exe scripts/eval_motor.py --live --case caserita --max-calls 5 --output motor-muestra.json
.\.venv\Scripts\python.exe scripts/eval_motor.py --live --max-calls 400 --output motor-desarrollo.json
```

Los conjuntos de [desarrollo](../scripts/fixtures/motor_005.jsonl), [reserva A](../scripts/fixtures/motor_005_holdout.jsonl), [reserva B](../scripts/fixtures/motor_005_reserva_b.jsonl) y [aceptación](../scripts/fixtures/motor_005_aceptacion.jsonl) se ejecutan por separado. Las tres reservas ya se utilizaron para corregir casos. Para medir generalización, conservar el primer informe de una reserva nueva sin consultar sus frases antes de la ejecución.

```powershell
.\.venv\Scripts\python.exe scripts/eval_motor.py --live --holdout --max-calls 150 --output motor-reserva.json
.\.venv\Scripts\python.exe scripts/eval_motor.py --live --reserva-b --max-calls 90 --output motor-reserva-b.json
.\.venv\Scripts\python.exe scripts/eval_motor.py --live --aceptacion --max-calls 90 --output motor-aceptacion.json
```

El límite cuenta solicitudes HTTP, incluidas las de especialistas y reintentos. El valor predeterminado es 400. El gasto depende del modelo y los tokens. Ante HTTP 401, 402 o 403 del proveedor, la ejecución se detiene después de la conversación en curso.

## Cómo interpretar el informe

- Cada línea de los archivos JSONL define una conversación. Los turnos incluyen la frase o la referencia a una solicitud anterior, las operaciones esperadas y, cuando corresponde, la empresa y la tarea. Los importes esperados se expresan en centavos. En una compra se indica SKU, cantidad de cajas, unidades por caja y costo unitario.
- En el ejemplo de Aceite Fino, el primer turno debe pedir el contenido de la caja sin alterar existencias. La respuesta «12» debe sumar 120 unidades en Principal por Bs 900. El saldo pasa de 7 a 127 unidades y el costo promedio de Bs 13,90 a Bs 7,85. El precio de venta se mantiene en Bs 18,50.
- El evaluador compara las tablas de ambas empresas antes y después de cada comando. Revisa productos, saldos, lotes, comprobantes, movimientos, asientos financieros, secuencias, permisos y auditoría. Las lecturas pueden dejar una traza de consulta. Los reintentos deben devolver la misma respuesta, sin otra llamada al modelo ni nueva auditoría.
- Una operación omitida falla. Si hay modificaciones persistentes que contradicen el resultado esperado, el turno también suma a `cambiosIndebidos`. El informe cuenta turnos afectados. Los errores pueden tener varias causas por turno. Se consultan las tareas pendientes desde la conversación del servidor y se comprueban versiones, pausas y cancelaciones.
- `p50ms` y `p95ms` miden el POST de cada comando, incluidos los fallidos. Excluyen la preparación de la tienda y las lecturas de control. Cada turno conserva el estado HTTP, la decisión disponible, el mensaje, las tablas alteradas y las llamadas al proveedor.
- `uso` suma los tokens y costos informados por el proveedor. Un campo queda en `null` si faltan datos en alguna llamada o no hubo llamadas. `objetivo19de20` queda en `null` fuera de una reserva completa en modo real, si no hubo tráfico o si falló alguna llamada al proveedor.
- El proceso devuelve código 1 ante fallos de desarrollo o una reserva real que no supera el objetivo. El informe JSON se genera igualmente si se indicó `--output`.
