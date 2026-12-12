# ORVIA · Entrega de la hackathon

**Cierre del sábado 12 de diciembre de 2026 a las 12:00 de México (UTC−6), 14:00 de Bolivia (UTC−4).** Según la convocatoria, la entrega se carga en **Mi equipo** y se puede modificar hasta el cierre.

## Descripción para el formulario

En una tienda pequeña, quien atiende al cliente también registra las ventas, actualiza el inventario y revisa los cobros al terminar el turno. Si anota una venta en un solo lugar, las existencias y las cuentas pueden quedar desactualizadas.

Con ORVIA, esa persona escribe o dicta en español. Puede preguntar «¿Cuánto cuestan dos Coca-Colas?» sin mover el inventario. Cuando pide registrar la venta, recibe un comprobante, se descuentan las dos unidades y se registra el ingreso. Al terminar el día puede consultar las ventas y descargar el detalle.

Usamos agentes de IA para interpretar las instrucciones y elegir las herramientas de la tienda. El coordinador identifica la intención y delega el pedido. En una venta, LangGraph organiza el trabajo de tres agentes. Comercial verifica el precio del catálogo y genera el comprobante. Inventario descuenta las unidades y Financiero registra el ingreso y el costo. El servidor comprueba los permisos y guarda los cambios juntos. La persona puede revisar cada paso en Auditoría.

## Panel de Deska para el formulario

**ORVIA · Cierre de caja** compara las ventas registradas en ORVIA con el total cobrado en efectivo, tarjetas y transferencias. Indica cuánto falta, cuánto sobra o si el cierre cuadra. Guarda el conteo por informe en Deska.

Para instalarlo, descarga el repositorio y abre Deska Desktop 2.9 o posterior. En **Marketplace → Yours → My panels → Create a panel → Load a folder**, selecciona la carpeta `deska/orvia-cierre`, donde está `panel.json`. Añade el panel al lienzo.

En ORVIA, pregunta «¿Qué ventas hubo hoy?» y pulsa **Guardar cierre para Deska**. En el panel, pulsa **Abrir archivo de cierre**, elige el JSON, escribe el total cobrado y pulsa **Comparar**. También puedes probarlo directamente con `docs/cierre-ejemplo.json`. Con 862,50 faltan Bs 17. Con 879,50 el cierre cuadra.

## Estado de la entrega

| Campo | Requisito de la convocatoria | Estado en esta carpeta |
| --- | --- | --- |
| Repositorio | Público en GitHub o GitLab | Falta confirmar la URL pública. Esta carpeta no tiene un remoto Git configurado. |
| Video | Hasta 2 min en YouTube, Loom, Google Drive o Vimeo. Debe reproducirse sin cuenta. | [Video final de 1:56](orvia-demo-subtitulada.mp4) con narración de QuantumCode y subtítulos en español. [Archivo SRT](orvia-demo.srt) y [guion](guion-orvia.md). Queda subir el MP4 y comprobar el enlace público. |
| Descripción | Problema, uso y agentes de IA | Texto listo en el primer apartado. |
| Enlace para probar | Opcional | No se identificó una URL pública de la aplicación. Omitir si solo está disponible en local. |
| Panel comunitario de Deska | Opcional, hasta 10 puntos extra. Explicar función e instalación. | [Panel](../deska/orvia-cierre/), instrucciones y [archivo de ejemplo](cierre-ejemplo.json) preparados. Falta probar la instalación en Deska Desktop. |

## Comprobaciones antes del envío

- Abrir repositorio y video en una ventana privada sin iniciar sesión. Reproducir el video hasta el final y confirmar que dura dos minutos o menos.
- Comprobar que el repositorio incluye la carpeta del panel y el JSON de ejemplo. Excluir credenciales, archivos de entorno y bases de datos locales.
- Cargar el panel en Deska Desktop y repetir los dos conteos. La prueba en Chromium usó el código del panel con un SDK simulado. El validador local de ejemplos solo admite SDK 1. Este panel declara SDK 8 y usa el permiso de agente, según la [guía de Deska para paneles con MCP](https://deska.dev/docs/panel-mcp) y la [referencia del manifiesto](https://deska.dev/docs/panel-manifest).
- Guardar desde **Mi equipo** y comprobar allí los enlaces enviados.
