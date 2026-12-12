# Pruebas de ORVIA para la hackathon

El 11 de diciembre de 2026 comparamos seis modelos de texto con diez casos por modelo y dos modelos de voz con una misma grabación. Gemini 2.5 Flash Lite completó los diez casos y obtuvo la menor mediana de tiempo entre los modelos que completaron todos. La configuración actual usa GPT‑6 Luna en el coordinador y en los especialistas. [Pruebas con lenguaje de tienda](./pruebas-chat-natural.md)

## Comparación con OpenRouter

| Modelo de texto | Casos correctos | Mediana por caso | USD informados en los diez casos |
| --- | ---: | ---: | ---: |
| Gemini 2.5 Flash Lite | 10/10 | 1,20 s | 0,0009872 |
| GPT-4.1 mini | 10/10 | 1,89 s | 0,0046208 |
| Claude Haiku 5.5 | 10/10 | 2,23 s | 0,0025387 |
| Muse Ember 1.1, ruta gratuita | 10/10 | 3,27 s | 0 |
| Qwen4 35B A3B | 9/10 | 1,28 s | 0,0006692 |
| GPT-5.4 mini | 8/10 | 1,39 s | 0,0096165 |

Cada caso usó una empresa temporal con el mismo catálogo en bolivianos. El evaluador comprobó el modelo devuelto por OpenRouter y validó los resultados contra los datos de ORVIA. Se deshabilitó el modelo de respaldo durante la comparación. Hubo once llamadas por modelo porque una venta necesitaba dos turnos para aclarar la cantidad. El reenvío del mismo identificador de venta debía recuperar el comprobante sin otra llamada.

Los tiempos incluyen el procesamiento de ORVIA, la inicialización de los datos de prueba y el proveedor. Los costos corresponden a los turnos de esta comparación y excluyen el desarrollo, los diagnósticos y las pruebas de voz. Se hizo una medición por combinación de modelo y escenario con los parámetros de su ruta. La ruta gratuita se volvió a medir tras ajustar el razonamiento obligatorio. [Mediciones por caso](./mediciones-openrouter.json)

### Qué se verificó

| Escenario | Resultado exigido |
| --- | --- |
| Venta en lenguaje coloquial | Producto y cantidad correctos, stock descontado, comprobante y auditoría. |
| Reenvío de la misma venta | Mismo comprobante y un solo descuento. Se comprobó dentro del caso de venta. |
| Cotización | Total calculado al precio real, sin movimiento de stock. |
| Falta la cantidad | Pregunta de aclaración y venta por la cantidad indicada en la respuesta. |
| Consulta de existencias | Cantidad del producto en la empresa activa. |
| Consulta financiera | Ingreso y utilidad compatibles con las ventas del día. |
| Venta con el apodo «coquitas» | Identificación de Coca-Cola y venta exacta de dos unidades. |
| Reposición de proveedor | Siete unidades adicionales de agua mineral, sin registrar una venta. |
| «No registres la venta» | Conservar ventas y existencias. Admitir una cotización o pedir aclaración. |
| Pedido fuera del alcance | Explicar el límite del sistema sin modificar los datos. |
| Producto ambiguo | Pedir que se identifique la bebida antes de registrar la operación. |

Qwen no completó la venta con el apodo. GPT-5.4 mini falló en la continuación de una venta con cantidad pendiente y en la pregunta para identificar una bebida ambigua. Estos resultados describen la configuración evaluada y este catálogo.

### Voz y navegador

Whisper Large V3 Turbo y GPT-4o Mini Transcribe transcribieron correctamente «¿Cuánto cuestan tres botellas de Coca-Cola?». Los tiempos observados fueron 0,97 s y 1,00 s respectivamente. Se utilizó una voz sintética en español latinoamericano. Una grabación breve no permite estimar la precisión con ruido, acentos distintos o el micrófono de la presentación.

En Chromium, la grabación pasó del botón de micrófono al backend y a OpenRouter. La cotización devolvió Bs 25,50 sin crear una venta. En otra prueba, una instrucción hablada de dos Coca-Colas produjo un comprobante de Bs 17,00, redujo el inventario de 124 a 122 unidades y apareció en auditoría. Esa segunda prueba usó una base temporal.

En el panel local de Mercado Andino, una venta por texto sin cantidad hizo que ORVIA pidiera el dato. Al recibir «Fueron cinco botellas», emitió el comprobante V-00077 por Bs 42,50 y dejó 114 unidades. Las pruebas de backend también cubren concurrencia, reintentos, reversión de operaciones y permisos entre empresas.

## Recorrido para el jurado

1. Abre Mercado Andino, pulsa el micrófono y di «Una clienta se llevó Coca-Colas y ya me pagó. Anota esa venta».
2. Detén la grabación, revisa la transcripción y envíala. Deja que alguien del jurado elija la cantidad cuando ORVIA la pida.
3. Abre **Ver comprobante**. En **Auditoría**, muestra el precio, el saldo anterior, el descuento y el ingreso registrado.
4. Para mostrar la diferencia entre preguntar y vender, pide «¿Cuánto cuestan tres botellas de Coca-Cola?». El sistema entrega la cotización y conserva las existencias.

La configuración de la clave y los comandos para repetir las pruebas están en la [guía del proyecto](../README.md). OpenRouter documenta los modelos y la interfaz utilizada para validar las respuestas. [Gemini 2.5 Flash Lite](https://openrouter.ai/google/gemini-2.5-flash-lite) · [GPT-4.1 mini](https://openrouter.ai/openai/gpt-4.1-mini) · [Whisper Large V3 Turbo](https://openrouter.ai/openai/whisper-large-v3-turbo) · [Salidas estructuradas](https://openrouter.ai/docs/guides/features/structured-outputs)
