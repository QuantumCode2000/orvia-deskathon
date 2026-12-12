# ORVIA · El trabajo continúa entre mensajes

La persona opera una tienda escribiendo o dictando en español. La IA interpreta la intención y propone datos. El servidor comprueba las herramientas autorizadas, el origen de los datos, las dependencias, el cálculo y el efecto real en la empresa.

## Criterios de entrega

- «Compré 10 cajas de aceite fino a 7,50 por unidad» deja pendiente el contenido de la caja. «12», «trae doce» o «cada caja trae 12» completan 120 unidades y Bs 900 sin confirmación adicional. En otra compra sin presentación se vuelve a preguntar, sin sugerir un valor.
- Una compra genera un lote con fecha, producto, almacén, cantidad y costo. La cantidad total, el movimiento, el lote, el promedio ponderado y la auditoría se guardan juntos. Se conserva el precio de venta. Las ventas usan el costo promedio al vender y mantienen su histórico. El lote sirve como historial de compras, sin asignar salidas por antigüedad ni vencimiento.
- Ante una pregunta intercalada, conservar el borrador. El chat permite retomarlo, rectificarlo o cancelarlo tras una recarga. Opciones y respuestas se validan en el servidor por empresa, usuario, tarea y versión. Recuperar un mensaje nunca vuelve a ejecutarlo.
- Los encargos conservan datos y exclusiones independientes. Preparar hasta 12 encargos con 4 intérpretes concurrentes, compartir únicamente referencias verificadas y aplicar los cambios en orden dentro de una transacción. Resolver los datos que falten antes de escribir y comprobar resultados.
- La conversación muestra resultados y controles. El panel en vivo presenta acciones, cálculos, traspasos de datos entre responsables y resultados comprobados. En móvil debe ser posible alternar entre chat y sistema. El resultado abre su ficha, informe o comprobante.
- Registrar etapa y motivo de una aclaración para distinguir fallos del intérprete y de la validación. Una frase ambigua o una consulta hipotética no genera movimientos.

## Interfaces

Los comandos admiten taskId, taskVersion y taskAction (answer, resume, pause, cancel). La conversación devuelve pendingTasks. GET /tasks/{id} consulta el trabajo propio y GET /products/{id}/purchases muestra los lotes en la empresa activa. Los clientes anteriores pueden seguir consultando el historial.

## Verificación

Usar tiendas aisladas, pruebas de servicio y de navegador. Comparar saldos, lotes, comprobantes, permisos, reintentos y persistencia. Evaluar 60 conversaciones y reservar otras 20 para medir generalización. El objetivo es 19 de 20 y cero escrituras incorrectas o duplicadas. Documentar por separado simulaciones y resultados con proveedor real.
