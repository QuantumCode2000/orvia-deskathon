# ORVIA · Conversación en la tienda

La persona puede saludar, describir una situación con errores de escritura, corregir un dato y cambiar de tema. El agente conserva los datos aportados dentro de la conversación de esa empresa. Una sugerencia del ejemplo es opcional.

| Conversación | Resultado observable |
| --- | --- |
| «Agrega pepsis a mi invenatios». «Pepsi es un nuevo producto». | Reconoce Pepsi y pregunta por el primer dato comercial que falta. |
| «Tengo doce botellas». «Las vendo a ocho». «Cada una me costó cinco». | Conserva cantidad, precio y costo entre turnos. Crea una sola ficha con esos valores y abre el producto. Si la tienda no especifica código, categoría o mínimo, genera un código y aplica General y cero como valores iniciales. |
| «¿Y cuántas quedan?» después del alta | Consulta las existencias del producto de la conversación en la misma empresa. |
| «Hola», «gracias» o «déjalo para después» | Contesta en español. Un saludo, una queja o una cancelación por sí solos no registran movimientos. |
| Cambio de empresa o rol de lectura | Los referentes pertenecen a la empresa activa. Cada operación vuelve a comprobar los permisos. |

La base de datos conserva los mensajes de cada usuario en cada empresa, con la respuesta o el error y su hora. Al volver a abrir el navegador, aparece el último tramo de la conversación. «Ver mensajes anteriores» recupera el resto. Una aclaración pendiente sigue disponible y la recuperación del historial solo lee las operaciones ya ejecutadas. Los turnos de la versión anterior se importan al abrir la pestaña que aún los conserva.
