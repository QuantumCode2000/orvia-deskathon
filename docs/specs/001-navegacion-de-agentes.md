# ORVIA · Navegación después de una instrucción

## Comportamiento esperado

Una persona pide un trabajo en el chat. Mientras se ejecuta, puede seguir los pasos en En vivo. Cuando el servidor confirma la operación, ORVIA abre la vista donde la persona puede comprobar el resultado o seguir trabajando. En escritorio conserva la conversación a la izquierda. En móvil abre Sistema y permite volver a Chat.

| Petición | Trabajo del sistema | Destino al terminar |
| --- | --- | --- |
| Registrar una venta | Comercial prepara la venta, Inventario descuenta las unidades y Financiero registra ingreso y costo en una transacción | Ventas, con el comprobante de esa venta |
| Cotizar un producto | Comercial usa el precio de catálogo para calcular el importe | Inventario, con el producto cotizado. El importe queda en el chat |
| Ver todo el catálogo | Inventario consulta la empresa activa | Inventario, con todos los productos y sin filtros anteriores |
| Consultar existencias, registrar entrada o salida, ajustar precio o crear producto | Inventario consulta o actualiza el artículo identificado | Inventario, filtrado al identificador exacto del producto |
| Consultar qué hay que reponer | Inventario busca existencias iguales o inferiores al mínimo | Inventario, con el filtro Por reponer, incluidos los agotados |
| Consultar ventas del día o históricas | Financiero prepara las filas y los totales del período | Ventas, con el informe solicitado. El chat conserva la tabla y la descarga |
| Exportar el informe anterior | Financiero recupera la misma consulta de la empresa y el usuario | Ventas, con la descarga del informe original |
| Abrir Ventas, Inventario, Auditoría, Empresa o En vivo | El coordinador valida el destino y el acceso | La sección solicitada |

«Qué debo reponer» consulta las existencias. Comprar mercancía a un proveedor requiere una capacidad de compras.

## Cómo se toma la decisión

FastAPI identifica a la persona y su empresa. Las instrucciones conocidas se interpretan localmente. Para otras formulaciones, OpenRouter propone una intención estructurada a partir del mensaje, las operaciones permitidas y las referencias de catálogo. Si hay una aclaración pendiente, recibe también la petición y la pregunta anteriores. El backend valida los parámetros, el rol y los módulos.

LangGraph coordina cuatro funciones con responsabilidades distintas. El coordinador resuelve las referencias y elige la ruta. Comercial atiende ventas y cotizaciones. Inventario atiende catálogo y movimientos. Financiero registra los importes o prepara los informes. Los servicios de Python operan sobre la base de datos y emiten los eventos que se ven en pantalla.

El resultado confirmado incluye un destino estructurado y, cuando corresponde, un identificador real de producto o comprobante. React abre una vista permitida de su propio panel. Las aclaraciones y los errores dejan una respuesta en la conversación. Una petición fuera de alcance ofrece acceso a los módulos disponibles en esa empresa. La actividad sigue disponible desde el historial.

En un pedido compuesto, el coordinador reparte las tareas entre áreas. Cada responsable crea un subagente por encargo y le da acceso a sus herramientas autorizadas. Inventario puede desglosar un precio compartido en un encargo por producto. Los subagentes devuelven sus propuestas antes de ejecutar cambios. Los encargos comparten las referencias de producto verificadas y los resultados de herramientas mediante el coordinador. El informe final se prepara cuando se completan todas las entregas.

## Criterios de aceptación

1. Cada operación habilitada y exitosa devuelve un destino. El módulo, período, filtro o registro coincide con el resultado de esa misma operación.
2. Una cotización y una consulta de reposición conservan las ventas y existencias. Una venta con stock insuficiente conserva los saldos y no abre un comprobante.
3. Si falta la cantidad de una venta, ORVIA pregunta antes de registrarla. Tras la respuesta abre el comprobante correcto. Reabrir un resultado desde el historial solo navega.
4. Los destinos respetan la empresa, el rol y los módulos vigentes. Una operación terminada en otra empresa no cambia la pantalla actual.
5. La navegación manual vuelve a la vista general de la sección. El usuario puede volver al chat y a la traza de la instrucción.
6. Una exclusión de productos rige para todo el pedido y se conserva al responder una aclaración. Un conflicto entre un cambio y una exclusión impide guardar el pedido entero.
7. El informe de un pedido con cambios de precio muestra el valor anterior y el final por producto. Las entregas individuales y el informe se pueden volver a consultar tras recargar el chat.
8. Si el navegador se desconecta durante un pedido compuesto ya delegado, el servidor termina el trabajo y guarda la respuesta. Reintentar con el mismo identificador recupera el resultado. Esta continuidad requiere que el proceso del servidor siga en ejecución.

## Para añadir una capacidad

La especificación de cada capacidad debe incluir una petición real, los datos imprescindibles, los permisos, las acciones de los servicios, el resultado visible y su destino. Añadir al menos un ejemplo de éxito y otro de ambigüedad o fallo permite comprobar el comportamiento antes de darla por terminada.
