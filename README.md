# ORVIA Core

**[Probar ORVIA en el navegador](http://95.111.237.54:8098/) · [Ver la demostración de 1 min 56 s](docs/orvia-chat.mp4) · [Leer el guion](docs/orvia-chat-guion.md) · [Probar el panel de Deska](#instalar-el-panel-comunitario-de-deska)**

ORVIA es un asistente de gestión para quienes atienden una tienda. Desde un chat en español pueden registrar entradas de mercadería, descontar pérdidas, cambiar precios, vender y revisar las cuentas del día.

## Qué problema resuelve

El proveedor entrega una caja con dos botellas rotas y una clienta espera para pagar. La persona que atiende tiene que anotar la entrada, separar la pérdida de la venta, actualizar el precio y emitir el comprobante. Si deja un paso para después, el inventario y la caja pueden dejar de coincidir. ORVIA permite pedir todo en un mensaje y revisar cada cambio mientras se atiende al cliente.

## Cómo probarlo en un minuto

1. Abre la [tienda de demostración](http://95.111.237.54:8098/) sin crear una cuenta. En **Mercado Andino**, selecciona **Probar cinco tareas en un mensaje**.
2. Revisa la instrucción, pulsa la flecha de envío una sola vez y sigue los encargos en **En vivo**.
3. Consulta el informe en el chat. Después pregunta «¿Qué productos tienen stock bajo?» para preparar el siguiente pedido.

> Ingresa 24 Coca-Colas, retira 2 botellas porque se rompieron, cambia su precio a 9 bolivianos, vende 6 Coca-Colas y dime cuánto vendí hoy. Dame un informe de los cambios.

En una tienda recién abierta, las 124 botellas iniciales pasan a **140**. Las dos rotas se registran como pérdida. Las seis vendidas a Bs 9 generan un comprobante por **Bs 54** y elevan el total del día a **Bs 916,50**.

La demo usa datos ficticios y una tienda temporal por navegador. Se reinicia tras 30 minutos de inactividad o al reiniciar el servidor. La conexión por IP usa HTTP y el chat acepta texto. Usa solo datos de ejemplo. Las consultas de IA se procesan en OpenRouter con un cupo compartido.

## Cómo usamos agentes de IA

El coordinador interpreta el mensaje mediante OpenRouter y distribuye las cinco tareas entre tres agentes. Cada uno trabaja con las herramientas y permisos de su área.

| Agente | Qué hace en el ejemplo |
| --- | --- |
| Inventario | Registra las 24 botellas, descuenta las dos rotas y cambia el precio de venta. |
| Comercial | Aplica el precio actualizado, registra la venta y genera el comprobante. |
| Financiero | Registra el ingreso y el costo, y calcula las ventas del día. |

LangGraph coordina los pasos de la venta. El servidor valida los permisos, calcula los importes y guarda los cambios del pedido en una sola transacción. Si falta un dato, el chat pide una aclaración. Si una operación falla, se revierte el pedido. En **Auditoría** se puede revisar qué ocurrió.

[Cómo desplegar la demo](docs/DEPLOYMENT-PROFILE.md) · [Código de los agentes](#código-de-los-agentes)

## Compras y tareas en el chat

En Mercado Andino, escribe «Compré 10 cajas de Aceite Fino a Bs 7,50 por unidad». Cuando Orvia pregunte el contenido de cada caja, responde «12». La compra agrega 120 unidades por Bs 900. En Inventario, **Ver lotes** muestra la fecha, el almacén, las unidades recibidas y los costos antes y después de la compra. El promedio se calcula para toda la empresa. Las ventas anteriores conservan el costo con que se registraron.

Mientras falta algún dato puedes consultar «¿Cuánto vendí hoy?» o pulsar **Nueva instrucción**. Luego pulsa **Retomar**. El panel **En vivo** muestra los encargos y el traspaso entre Inventario y Financiero. Los mensajes y las tareas pendientes se recuperan al recargar. Los lotes registran recepciones, sin seguimiento de vencimientos ni consumo por lote.

[Especificación 005](docs/specs/005-motor-de-agentes.md) · [Evaluación reproducible](docs/evaluacion-motor-005.md)

Al actualizar, compila la interfaz con `npm run build` y reinicia la instancia. El servidor crea las tablas de tareas, eventos, pasos y compras sin borrar el historial. La instalación local con `backend.main:app` comparte un usuario por instalación. Las consultas y operaciones con lenguaje libre requieren OpenRouter configurado en el backend. La compra del ejemplo admite resolución local.

Puedes empezar escribiendo solo «aceite fino». ORVIA busca en el catálogo de la empresa. Si lo encuentra, abre su ficha. Si el artículo falta y tienes permiso, ofrece crearlo y pregunta por los datos necesarios. Después puedes referirte a él diciendo «quiero cambiar su precio». [Herramientas del chat](docs/specs/004-herramientas-en-el-chat.md) · [Pruebas de conversación](docs/pruebas-chat-natural.md) · [Criterios de la hackathon](docs/specs/002-entrega-hackathon.md)

La [especificación de navegación de los agentes](docs/specs/001-navegacion-de-agentes.md) describe el trabajo de cada agente, el destino de cada operación y los criterios para añadir capacidades.

Prototipo local para ejecutar operaciones de una empresa mediante instrucciones en español. El panel usa React, TypeScript, shadcn/ui y Vite. FastAPI sirve la API y el panel compilado desde el mismo puerto. PostgreSQL guarda las operaciones y LangGraph coordina los servicios comerciales, de inventario y financieros.

## Probar la primera venta

1. Abre [el panel local](http://127.0.0.1:8077) y selecciona **Mercado Andino**.
2. Pulsa **Registrar venta** en el chat o, con IA habilitada, dicta «Me acaban de comprar cinco Coca-Colas, anótalo por favor».
3. Envía la instrucción con **Enter**. A precio inicial de Bs 8,50, se registran Bs 42,50 y se descuentan cinco unidades.
4. En **En vivo**, sigue el trabajo del coordinador y de los agentes de ventas, inventario y finanzas. Abre el comprobante para consultarlo o imprimirlo. En **Auditoría** puedes ver el precio aplicado, la actualización de stock y el registro financiero.

En escritorio la conversación permanece a la izquierda mientras navegas por los módulos de la derecha. En móvil, alterna entre **Chat** y **Sistema**. La base de datos guarda el historial por usuario y empresa. Puedes cerrar la pestaña, abrir otra y retomar la conversación. **Ver mensajes anteriores** carga los turnos más antiguos. Al actualizar desde la versión previa, recarga la pestaña donde conversabas para recuperar lo que aún guarda.

En el chat puedes preguntar **¿Qué ventas hubo hoy?** o **Muéstrame las ventas totales**. El informe muestra cada comprobante, las unidades y el importe de la empresa seleccionada. El día se calcula con la hora de La Paz. Pulsa **Descargar CSV** o pide **¿Y en CSV?** para obtener todas las filas del informe. La consulta funciona también con el rol de solo lectura.

Cada envío lleva un identificador para que un reintento de red recupere el mismo resultado. La venta, el movimiento de existencias, el asiento financiero y la auditoría comparten una transacción. Un saldo insuficiente cancela la operación completa.

## Espacios y permisos de demostración

La demo abre una sesión local de Alex Rivera. En Mercado Andino puede vender, registrar productos, ajustar existencias, actualizar precios y configurar módulos. En Café Altura puede consultar los datos de esa empresa. El backend comprueba la pertenencia, el rol y los módulos en cada operación.

La consola acepta frases libres mediante OpenRouter. Si falta la cantidad o el producto, pide el dato antes de ejecutar. Las órdenes exactas de la guía también funcionan con el intérprete local. Los cálculos y movimientos los ejecutan los servicios de la empresa en una transacción.

Puedes dar de alta un artículo diciendo «Pepsi es un nuevo producto». ORVIA recuerda las respuestas sobre existencias, precio de venta y costo. Para el alta conversacional, si omites código, categoría y mínimo, el sistema genera un código y usa la categoría General y el mínimo cero. La conversación toma como contexto hasta seis turnos recientes de la empresa seleccionada.

## Instalar el panel comunitario de Deska

**ORVIA · Cierre de caja** compara las ventas registradas en ORVIA con lo que cobraste en efectivo, tarjetas y transferencias. Muestra cuánto falta, cuánto sobra o si la caja cuadra. Deska guarda el conteo de cada cierre en tu equipo.

1. Descarga y descomprime el repositorio o clónalo. En Deska Desktop 2.9 o posterior, abre **Marketplace → My panels** y baja hasta **Create a panel**.
2. Pulsa **Load a folder** y selecciona la carpeta [deska/orvia-cierre](deska/orvia-cierre), que contiene `panel.json`. Cuando aparezca **Ready**, pulsa **Add to canvas**.
3. En el panel, pulsa **Abrir archivo de cierre** y elige [docs/cierre-ejemplo.json](docs/cierre-ejemplo.json). El archivo contiene cuatro ventas de Mercado Andino por **Bs 879,50**.
4. En **Total cobrado (Bs)** escribe `862,50` y pulsa **Comparar**. Repite con `879,50` para comprobar ambos resultados.

| Total cobrado | Resultado esperado |
| --- | --- |
| Bs 862,50 | Faltan Bs 17,00 |
| Bs 879,50 | El cierre cuadra |

Para usar las ventas de tu sesión, pregunta «¿Qué vendimos hoy?» en el [chat de ORVIA](http://95.111.237.54:8098/). En el informe diario pulsa **Guardar cierre para Deska** y abre el JSON descargado en el panel. El archivo refleja las ventas hasta ese momento. Si registras más ventas, genera un cierre nuevo.

### Acciones MCP verificadas en Deska Desktop 2.10.0

Probamos las tres acciones desde **Try an action** con el archivo de ejemplo. La consulta devolvió `faltante` con una diferencia de −1700 centavos en el primer conteo y `cuadra` con diferencia cero en el segundo.

Para repetir la prueba, abre **ORVIA · Cierre de caja** en **Loaded folders** y comprueba que el MCP del panel esté habilitado. En **Try an action**, selecciona cada acción y pulsa **Run**. Los importes de la API se expresan en centavos.

| Acción | Qué hace |
| --- | --- |
| `importar_cierre` | Pega el contenido completo del JSON en `informe` para abrir el cierre. |
| `consultar_cierre` | Ejecuta sin argumentos para obtener el `id` del cierre, la empresa, las ventas y el total. Repite después de cada conteo para consultar la diferencia y el estado. |
| `conciliar_cobros` | Usa el `id` del cierre y escribe `86250` o `87950` en `centavos` para registrar el conteo. |

Desde una tarea local supervisada también puedes pedir «Consulta el cierre abierto de ORVIA» o «Conté 862,50 bolivianos. Compara mis cobros con este cierre». Para una carpeta de desarrollo, Deska expone las acciones mediante `panels_connected` y `panel_action`. [Guía de paneles MCP de Deska](https://deska.dev/docs/panel-mcp)

## Conectar la IA y la voz

Utiliza una clave de usuario de [OpenRouter](https://openrouter.ai/settings/keys) con saldo para los modelos de pago. Agrégala a `.env` en la raíz del proyecto, que solo utiliza el backend y que está excluido de Git. Conserva las líneas existentes de PostgreSQL y sesión. Para rotarla, reemplaza el valor de `OPENROUTER_API_KEY`.

```dotenv
OPENROUTER_API_KEY=tu_clave_de_openrouter
OPENROUTER_MODEL=openai/gpt-6-luna
OPENROUTER_FALLBACK_MODEL=openai/gpt-6-luna
OPENROUTER_SPECIALIST_MODEL=openai/gpt-6-luna
OPENROUTER_TRANSCRIPTION_MODEL=openai/whisper-large-v3-turbo
```

Reinicia la instancia local con `.\scripts\iniciar_demo.ps1 -Reiniciar` y recarga el panel. En la cabecera del chat aparece **IA habilitada**. Para Luna, OpenRouter prioriza OpenAI, después Azure y permite otras rutas compatibles del mismo modelo. Si configuras otro modelo de respaldo, ORVIA también puede recurrir a él ante un fallo temporal de la ruta principal.

Para una petición libre, el coordinador decide a qué agente delegarla. Comercial interpreta ventas y cotizaciones, Inventario elige herramientas de existencias y catálogo, y Financiero prepara informes y análisis de precios. Cada especialista usa el modelo configurado en `OPENROUTER_SPECIALIST_MODEL` con sus propias instrucciones y herramientas permitidas. Las instrucciones directas reconocidas pueden pasar al servicio local. Los servicios verifican permisos y ejecutan los movimientos en la base de datos.

Para dictar, concede el permiso de micrófono, pulsa **Dictar instrucción**, habla y pulsa **Detener grabación**. El backend envía la grabación a OpenRouter para transcribirla. Puedes revisar y editar el texto antes de enviarlo. En navegadores con reconocimiento nativo y sin grabación compatible, ORVIA puede usar el reconocimiento del navegador. La lectura en voz alta de los resultados usa la síntesis del navegador.

El coordinador envía al modelo la instrucción, la aclaración en curso si existe, las operaciones habilitadas y referencias del catálogo de la empresa. Los precios, las cantidades disponibles, los comprobantes y las ganancias provienen de la base de datos.

## Arranque en Windows

Requisitos: Node.js 22.12 o posterior, Python 3.10 o posterior, uv y Docker con el motor Linux activo. Desde la carpeta del proyecto:

```powershell
python scripts/init_env.py
uv venv --python python .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
npm ci
npm run build
docker compose up -d --wait db
.venv/Scripts/python.exe -m uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8077
```

El panel queda en [127.0.0.1:8077](http://127.0.0.1:8077). PostgreSQL escucha en el puerto local 55438 y conserva los datos en el volumen de Compose. El primer arranque crea dos empresas y su historial de ejemplo. Para el trabajo diario, basta con iniciar la base y Uvicorn. Después de editar el frontend, vuelve a compilarlo o usa `npm run dev` y abre el puerto 5177.

Para ejecutar una demo independiente con SQLite, inicia Uvicorn sin cargar el archivo `.env` y con `DATABASE_URL` sin definir. Los datos se guardan en `orvia.db`.

## Verificación

```powershell
.venv/Scripts/python.exe -m pytest -q backend/tests
npm run build
npx playwright-core install chromium
.venv/Scripts/python.exe scripts/check_panel.py
```

La prueba del panel inicia una instancia temporal con datos aislados. Comprueba la venta, el comprobante, la persistencia de los cambios, el rechazo por falta de stock, los permisos y la navegación móvil. Para reutilizar un Chromium instalado, define `ORVIA_CHROMIUM` con la ruta al ejecutable.

Las evaluaciones externas usan datos de demostración y una base temporal por caso. Sin `--live` imprimen el plan de pruebas. Con `--live` usan la clave de OpenRouter de la raíz del proyecto.

```powershell
.venv/Scripts/python.exe scripts/eval_chat_libre.py --live --model openai/gpt-6-luna
.venv/Scripts/python.exe scripts/eval_openrouter.py --live --suite core --model openai/gpt-6-luna
.venv/Scripts/python.exe scripts/eval_speech.py --live
.venv/Scripts/python.exe scripts/check_panel.py --live-voice
.venv/Scripts/python.exe scripts/check_panel.py --live-team
```

La prueba de venta por voz utiliza un micrófono simulado en Chromium, transcripción, interpretación y una base temporal. La comparación histórica de seis modelos incluye las mediciones por escenario. [Resultados de la hackathon](docs/pruebas-hackathon.md)

## Alcance del prototipo

Una instrucción puede generar hasta doce subtareas con el equipo de IA habilitado. El chat muestra quién ejecutó cada tarea. Las consultas independientes pueden avanzar a la vez. Los cambios de un mismo pedido se guardan en una sola transacción siguiendo el orden solicitado. La identidad de demostración se abre automáticamente en el equipo local.

## Código de los agentes

El [coordinador](backend/agents/coordinador.py) interpreta la petición con OpenRouter y reparte encargos entre [Comercial](backend/agents/comercial.py), [Inventario](backend/agents/inventario.py) y [Financiero](backend/agents/financiero.py). Cada responsable crea [subagentes por encargo](backend/agents/encargo.py) con las herramientas del área y los permisos del usuario. El [grafo de LangGraph](backend/agents/workflow.py) conecta los servicios de una operación. Por ejemplo, una venta pasa por Comercial, Inventario y Financiero.

«No toques Aceite Fino ni Leche PIL. Cambia el precio de Coca-Cola y Agua mineral a 9 y dame un informe de los cambios» crea dos encargos de Inventario. El [coordinador del pedido](backend/multitask.py) mantiene la lista de productos protegidos durante ambos encargos. El [relator](backend/agents/relator.py) recibe sus resultados y compara las fichas antes y después. La prueba de navegador `--live-team` ejecuta este recorrido en una tienda temporal.
