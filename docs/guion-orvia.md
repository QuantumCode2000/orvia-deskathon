# ORVIA · Dos preguntas y una venta

**Guion para la hackathon · 1 min 56 s · Horizontal 16∶9**  
[Ver el video narrado por QuantumCode](./orvia-demo-subtitulada.mp4) · [Subtítulos en español](./orvia-demo.srt) · [Descripción y entrega](./entrega-orvia.md) · [Ensayo con capturas](./ensayo-orvia.html)

Quien atiende una tienda cuenta la historia en primera persona. Los mismos Bs 17 conectan la consulta de precio, la venta y la diferencia que aparece en Deska al cerrar la caja.

## Guion de grabación

Leer solo los párrafos en cita. Las indicaciones debajo de cada uno son para la captura y la edición.

### 00:00–00:10 · La pregunta

> «¿Cuánto cuestan dos Coca-Colas?» Diecisiete bolivianos. ¿Y cuántas vendí? Ninguna. Mi clienta solo preguntó el precio.

Abrir con la pregunta ya escrita. Enviar y acercar la respuesta de Bs 17. Hacer una pausa antes de «Ninguna».

### 00:10–00:22 · Quién usa ORVIA

> Atiendo una tienda. Si anoto la venta y olvido actualizar el inventario, las cuentas se complican. Con ORVIA, un asistente en español, lo hago desde el chat.

Abrir el plano para ubicar el chat a la izquierda y el inventario a la derecha. Dejar visible la fila de Coca-Cola con 124 unidades.

### 00:22–00:32 · El billete de veinte

> «¿Y me alcanza con veinte?» ORVIA recuerda las dos botellas. Le sobran tres bolivianos. El inventario sigue en ciento veinticuatro.

Enviar la segunda pregunta sin repetir el producto. Acercar el vuelto de Bs 3 y volver a la misma fila. El saldo sigue en 124.

### 00:32–00:40 · La compra

> Al final, mi clienta paga por transferencia. Escribo «Registra una venta de dos Coca-Colas».

Mostrar la instrucción completa y pulsar Enviar una vez. Conservar el cambio de Inventario a Ventas en la misma toma.

### 00:40–00:48 · El comprobante

> Acá está el comprobante por diecisiete bolivianos. Fíjate en el número. Termina en setenta y seis.

Acercar el número V-00076 y el total de Bs 17. Mantener ambos legibles durante dos segundos.

### 00:48–01:01 · El coordinador

> ¿Cómo funciona por dentro? Con la inteligencia artificial activa, el coordinador interpreta mi pedido y lo deriva al agente comercial. El sistema comprueba mis permisos antes de vender.

Pulsar Ver actividad en la respuesta de la venta. En la red de agentes, seguir al Coordinador. Desplegar Ver secuencia de ejecución y acercar las primeras líneas.

### 01:01–01:16 · Los tres agentes

> En Auditoría veo cada paso. Comercial verificó el precio del catálogo y generó el comprobante. Inventario descontó dos botellas. Financiero registró el ingreso y el costo de la venta.

Pulsar Ver auditoría y abrir Venta registrada. Ampliar Pasos de la operación. Seguir cada línea con el cursor al nombrarla y dejar visible el costo de Bs 10,40.

### 01:16–01:25 · Las dos botellas

> Antes tenía ciento veinticuatro botellas. Ahora quedan ciento veintidós. La venta y los movimientos se guardaron juntos.

Cerrar el detalle. Mostrar el cambio de 124 a 122 en el chat y abrir Inventario para confirmar el nuevo saldo en la fila de Coca-Cola.

### 01:25–01:36 · El informe diario

> «¿Qué ventas hubo hoy?» Ahí está el comprobante que termina en setenta y seis. Guardo el cierre para Deska.

Enviar la cuarta frase. Acercar la fila V-00076 por Bs 17. Mostrar las 4 ventas por Bs 879,50 y pulsar Guardar cierre para Deska. Se descarga un JSON.

### 01:36–01:56 · Cierre en Deska

> En nuestro panel de Deska abro el archivo y comparo mis cobros. Faltan diecisiete bolivianos. ¿Te suena? Reviso mis pagos. Me olvidé de sumar la transferencia de las dos botellas. La incluyo y ahora sí, el cierre cuadra.

Abrir el JSON en ORVIA · Cierre de caja. Introducir 862,50 y pulsar Comparar. Mantener «Faltan Bs 17,00». Revisar el conteo, incluir la transferencia y comparar 879,50. Cerrar sobre «El cierre cuadra».

## Preparación de la toma

- Grabar una sesión continua de Mercado Andino. Usar las cuatro frases de la tabla en orden. Si cambian el comprobante o los saldos, ajustar la voz a la grabación.
- Leer como si estuvieras en el mostrador. Reservar cuatro segundos de margen hasta el máximo de dos minutos.
- Si se graba con IA, conservar el indicador de IA habilitada y la delegación real. El ensayo muestra la ruta local. Para la grabación se puede usar el rótulo «LangGraph coordina los pasos de la venta» junto a la red de agentes.
- Mostrar el archivo de cierre y el panel ya instalado. Dejar los pasos de instalación en la descripción para dedicar los últimos veinte segundos a la conciliación.
- La transferencia es parte del ejemplo. La persona revisa sus pagos y corrige el total a mano. El panel compara importes y no tiene acceso a los movimientos bancarios.

| Mensaje exacto en el chat | Qué comprobar en la toma |
| --- | --- |
| ¿Cuánto cuestan dos Coca-Colas? | Dos a Bs 8,50 dan Bs 17. Siguen las 124 unidades. |
| ¿Y me alcanza con veinte? | Quedan Bs 3 de vuelto. Siguen las 124 unidades y las 3 ventas del día. |
| Registra una venta de dos Coca-Colas | Aparece V-00076. Quedan 122 unidades. Ingreso de Bs 17 y costo de Bs 10,40. |
| ¿Qué ventas hubo hoy? | Hay 4 ventas por Bs 879,50. V-00076 figura una vez. El JSON exportado contiene el total y la cantidad de ventas. |

## Grabación final

El 12 de diciembre de 2026 se grabó la venta en Chromium con el intérprete local y una tienda temporal. Se verificaron el saldo, la auditoría, el informe y el JSON. La vista previa del panel usa su código real y simula el almacenamiento y los eventos de Deska. Falta comprobar la carga en Deska Desktop.

Las diez tomas de voz se generaron con QuantumCode mediante la API de Fish Audio. Los subtítulos integrados y el archivo SRT usan los tiempos de la narración en español.

[Archivo de cierre del ensayo](./cierre-ejemplo.json) · [Flujo de agentes](../backend/agents/workflow.py) · [Panel de Deska](../deska/orvia-cierre/) · [Prueba de exportación](../backend/tests/test_closing_export.py)
