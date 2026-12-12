# ORVIA · Herramientas dentro de la conversación

La persona describe qué necesita. El coordinador recibe el catálogo de herramientas autorizadas para la empresa, interpreta los datos y pide al servicio correspondiente que consulte o cambie los registros. La interfaz muestra la respuesta, las acciones que se pueden tomar y el resultado del servicio.

| Petición | Comportamiento |
| --- | --- |
| «Aceite fino» o «¿hay aceite fino?» | Busca en el catálogo activo de la empresa. Muestra la ficha si hay una coincidencia y ofrece elegir si hay varias. |
| «¿Hay harina de amaranto?» sin coincidencias | Ofrece crear el producto únicamente a quien pueda hacerlo. Aceptar inicia el alta guiada. Rechazar conserva el catálogo. |
| «Analiza mis precios» | Calcula precio de venta, costo y margen a partir de los productos de la tienda. |
| «Quiero cambiar su precio» | Recupera el producto de la conversación o pregunta cuál es, pide el importe faltante y aplica el cambio autorizado. |
| «Corrige el nombre», «cambia su categoría» o «quita ese producto» | La ficha admite cambios de catálogo. Retirar una ficha requiere confirmación y existencias en cero. Las ventas históricas conservan el nombre y los importes con los que se registraron. |
| «Crea un almacén» o «traspasa unidades» | Solicita el nombre o los datos del traslado que falten. Comprueba empresa, artículo, origen, destino y saldo. El traspaso conserva el total de la empresa. |
| «Conté siete en el almacén Sur, corrige el saldo» | Registra la diferencia entre el conteo y el saldo de ese almacén. Admite cero. Si se omite la ubicación, usa Principal y lo indica en la respuesta. |
| «Quita todas las Coca-Colas del inventario» | Lee el saldo actual y registra una salida por esa cantidad. Conserva la ficha y las ventas. Si se indica «del almacén Sur», descuenta únicamente allí. «Todas» retoma una aclaración de cantidad del mismo retiro. |
| «Quita solo las vencidas» | El inventario conoce cantidades por producto y almacén. Si el filtro requiere fechas por lote, explica qué dato falta y cómo registrar la cantidad identificada. |
| «¿Qué vendimos hoy?» | Muestra las ventas reales del día y el CSV correspondiente. |

Los botones del chat envían mensajes por el mismo camino que el teclado y el dictado. El servidor comprueba rol y módulos en cada ejecución. Un mensaje ambiguo debe abrir una aclaración. Las operaciones registradas tienen identificador de reintento y auditoría. El alcance incluye herramientas dentro de ORVIA y excluye la administración de usuarios.

El catálogo autenticado está en `GET /api/companies/{company_id}/tools`. La aplicación envía el texto y las referencias de la conversación a `POST /api/companies/{company_id}/commands` o a su versión con eventos de progreso. El coordinador identifica la intención y el servicio comprueba los datos dentro de la empresa antes de responder.
