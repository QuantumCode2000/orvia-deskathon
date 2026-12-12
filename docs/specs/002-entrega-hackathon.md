# ORVIA · De una venta al cierre del día

## Persona y resultado

Una persona que atiende una tienda dice qué se llevó el cliente, recibe el comprobante y ve el inventario actualizado. Al terminar el turno puede pedir el informe del día y descargar las ventas. [Demo de la tienda](../demo-orvia.mp4)

## Evidencia para la rúbrica

| Criterio | Qué debe poder comprobar el jurado |
| --- | --- |
| Resultado de punta a punta · 30 | Dar una instrucción, ver el comprobante y comprobar que las existencias y el registro de ingresos cambiaron una sola vez. |
| Trabajo de los agentes · 25 | Ver la interpretación, la coordinación, el descuento y el registro con sus datos reales. Una consulta conserva el stock. |
| Para el consumidor · 20 | Completar el recorrido desde la tienda en español, en escritorio o móvil, sin entrar a una terminal. |
| Originalidad · 15 | Mostrar cómo una conversación opera la tienda, abre la ficha o el documento resultante y permite seguir trabajando sobre él. La valoración corresponde al jurado. |
| Video y descripción · 10 | En un máximo de dos minutos identificar a la persona, ver la petición, observar su resultado y entender qué ejecutó cada agente. |

## Panel comunitario de Deska · Opcional, hasta 10 puntos extra

La convocatoria permite incluir el panel en esta entrega. Para optar a la bonificación hay que explicar qué hace y cómo se instala. [Descripción y pasos de instalación](../entrega-orvia.md) · [Guion de la demo](../guion-orvia.md) · [Cierre de prueba](../cierre-ejemplo.json)

1. El archivo proviene de un informe diario congelado, con sesión y permisos de la empresa. Contiene la empresa, fecha, hora de corte, identificador, cantidad de ventas e importe en centavos de boliviano.
2. El panel abre el archivo localmente. Una tarea también puede cargar su contenido. Los datos persisten al volver a abrir el panel.
3. Solo se compara el total cobrado para el mismo informe. Una diferencia negativa representa un faltante y una positiva un excedente. Un informe todavía sin conteo dice «Pendiente». Un día con cero ventas es válido.
4. Reimportar el mismo informe conserva su conteo. Un documento inválido o una acción dirigida al corte anterior conserva el cierre actual.
5. El conteo incluye todos los medios de pago y excluye fondo inicial y movimientos ajenos a estas ventas. El prototipo registra la conciliación en Deska. Los saldos de ORVIA se consultan al corte exportado.
