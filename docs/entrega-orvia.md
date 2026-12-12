# ORVIA · Entrega de la hackathon

**Cierre del sábado 12 de diciembre de 2026 a las 12:00 de México (UTC−6), 14:00 de Bolivia (UTC−4).** Según la convocatoria, la entrega se carga en **Mi equipo** y se puede modificar hasta el cierre.

## Descripción para el formulario

ORVIA ayuda a quienes atienden una tienda a mantener el inventario y la caja al día. Mientras atienden al cliente, pasar de una pantalla a otra para registrar entradas, pérdidas, precios y ventas puede llevar a omitir pasos.

En el chat se pueden pedir varias tareas en un solo mensaje. Por ejemplo, «Ingresa 24 Coca-Colas, retira 2 botellas porque se rompieron, cambia su precio a 9 bolivianos, vende 6 Coca-Colas y dime cuánto vendí hoy. Dame un informe de los cambios».

Usamos un agente coordinador de IA para interpretar el mensaje y repartir las tareas. Inventario actualiza las existencias y el precio, Comercial registra la venta y genera el comprobante, y Financiero calcula el total del día. El servidor valida los permisos y guarda los cambios juntos. La persona puede seguir el trabajo en vivo y revisar el informe en el chat.

## Panel de Deska para el formulario

**ORVIA · Cierre de caja** compara las ventas registradas en ORVIA con el total cobrado en efectivo, tarjetas y transferencias. Indica cuánto falta, cuánto sobra o si el cierre cuadra. Guarda el conteo por informe en Deska.

Para instalarlo, descarga el repositorio y abre Deska Desktop 2.9 o posterior. En **Marketplace → Yours → My panels → Create a panel → Load a folder**, selecciona la carpeta `deska/orvia-cierre`, donde está `panel.json`. Añade el panel al lienzo.

En ORVIA, pregunta «¿Qué ventas hubo hoy?» y pulsa **Guardar cierre para Deska**. En el panel, pulsa **Abrir archivo de cierre**, elige el JSON, escribe el total cobrado y pulsa **Comparar**. También puedes probarlo directamente con `docs/cierre-ejemplo.json`. Con 862,50 faltan Bs 17. Con 879,50 el cierre cuadra.

## Estado de la entrega

| Campo | Requisito de la convocatoria | Estado en esta carpeta |
| --- | --- | --- |
| Repositorio | Público en GitHub o GitLab | [QuantumCode2000/orvia-deskathon](https://github.com/QuantumCode2000/orvia-deskathon) |
| Video | Hasta 2 min en YouTube, Loom, Google Drive o Vimeo. Debe reproducirse sin cuenta. | [Demo de cinco tareas en 1:56](orvia-chat.mp4) con narración de QuantumCode y subtítulos en español. [Archivo SRT](orvia-chat.srt) y [guion](orvia-chat-guion.md). Queda subir el MP4 a una de las plataformas admitidas y comprobar el enlace público. |
| Descripción | Problema, uso y agentes de IA | Texto listo en el primer apartado. |
| Enlace para probar | Opcional | [Abrir ORVIA sin cuenta](http://95.111.237.54:8098/). Usar datos ficticios. |
| Panel comunitario de Deska | Opcional, hasta 10 puntos extra. Explicar función e instalación. | [Panel](../deska/orvia-cierre/), instrucciones y [archivo de ejemplo](cierre-ejemplo.json) preparados. Falta probar la instalación en Deska Desktop. |

## Comprobaciones antes del envío

- Abrir repositorio y video en una ventana privada sin iniciar sesión. Reproducir el video hasta el final y confirmar que dura dos minutos o menos.
- Comprobar que el repositorio incluye la carpeta del panel y el JSON de ejemplo. Excluir credenciales, archivos de entorno y bases de datos locales.
- Cargar el panel en Deska Desktop y repetir los dos conteos. La prueba en Chromium usó el código del panel con un SDK simulado. El validador local de ejemplos solo admite SDK 1. Este panel declara SDK 8 y usa el permiso de agente, según la [guía de Deska para paneles con MCP](https://deska.dev/docs/panel-mcp) y la [referencia del manifiesto](https://deska.dev/docs/panel-manifest).
- Guardar desde **Mi equipo** y comprobar allí los enlaces enviados.
