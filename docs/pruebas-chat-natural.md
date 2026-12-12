# Pruebas con lenguaje de tienda

Se usaron empresas de prueba independientes para comprobar el resultado en el catálogo, los saldos y los comprobantes. La demo dura 41 segundos y muestra una venta real en una de esas empresas. [Ver el video](demo-orvia.mp4)

| Recorrido | Qué se observó |
| --- | --- |
| Búsqueda, alta y memoria en el navegador con OpenRouter | «Aceite Fino» abrió su ficha. «¿Hay néctar de tumbo?» ofreció crear el producto. El alta dejó 12 unidades, precio Bs 8 y costo Bs 5. Una pregunta sobre «ese producto» devolvió las 12 unidades. Otro navegador recuperó los siete turnos. |
| Venta dictada | Una grabación de prueba en español pasó por el micrófono simulado de Chromium, la transcripción y el chat. Dos Coca-Colas generaron un comprobante de Bs 17 y el stock pasó de 124 a 122. Una segunda venta de tres unidades lo dejó en 119. |
| Almacenes con OpenRouter | El alta de Miraflores y un traslado repartieron 124 unidades entre Principal y Miraflores en 117 y 7. El servicio rechazó sacar 12 de Miraflores. En otro traslado pidió las ubicaciones pendientes y dejó los saldos en 114 y 10. |
| Edición, análisis y archivo | Con respuestas de modelo simuladas y servicios de datos reales, se cambió un costo de Bs 10 a Bs 12,34, se comprobó un margen de 38,30 % y se archivó una ficha de stock cero tras confirmar. Reintentar la confirmación produjo un único evento de archivo. La revisión automática bloqueó esa prueba con el proveedor externo por el uso de la credencial configurada junto con el contexto del catálogo. |
| Continuidad y permisos | Las pruebas de API comprueban paginación de más de 50 turnos, recuperación de errores, separación por empresa, selección del producto al responder a una aclaración y rechazo de operaciones sin permisos. |
| Escritorio y teléfono | Se comprobó navegación, catálogo, ventas e historial en Chromium entre 320 y 1660 px. Se probaron las acciones dentro del chat y el doble clic durante una confirmación. |

## Frases fuera de los ejemplos

Con GPT‑6 Luna en el coordinador y en los especialistas, el equipo completó 13 de 13 conversaciones del conjunto principal y 4 de 4 del conjunto adicional en una ronda real por OpenRouter. En otra tienda temporal, el coordinador delegó una venta de dos unidades a Comercial, la consulta de saldo a Inventario y el informe diario a Financiero. El comprobante fue por Bs 17 y el saldo pasó de 124 a 122. Se comprobó también que Luna respondió a una solicitud dirigida exclusivamente a Azure, la segunda ruta configurada. [Modelo en OpenRouter](https://openrouter.ai/openai/gpt-6-luna)

Una primera batería en OpenRouter con Gemini 2.5 Flash Lite completó 9 de 13 conversaciones. El intérprete extraía campos correctos que el validador rechazaba, entre ellos el nombre de un producto mal escrito y una corrección de cantidad. Tras ajustar la validación, Gemini completó 13 de 13 en otra ronda y GPT-4.1 mini completó 12 de 13. En una ronda adicional con cuatro casos distintos, Gemini completó tres. «Déjalo nomás, lo vemos otro día» conservó una aclaración pendiente. Se corrigió la cancelación y se cubrió con una prueba de regresión en la API. Cada ronda mide esas frases, ese catálogo y la respuesta puntual del proveedor. [Evaluador](../scripts/eval_chat_libre.py)

## Reproducir

Con el entorno instalado y el panel compilado, ejecuta desde la raíz del proyecto.

```powershell
.venv/Scripts/python.exe -m pytest -q backend/tests
.venv/Scripts/python.exe scripts/check_panel.py
node scripts/check_chat_actions.mjs
```

Las siguientes pruebas usan la clave de OpenRouter del entorno y una base temporal. Las llamadas se cobran según el modelo configurado. Para probar el dictado en el equipo de la presentación, también conviene usar su micrófono y su navegador.

```powershell
.venv/Scripts/python.exe scripts/eval_chat_libre.py --live
.venv/Scripts/python.exe scripts/check_warehouse_chat.py --live
.venv/Scripts/python.exe scripts/check_panel.py --live-voice
```
