# Asistente de IA para ferreterías — altavision.ai/asistente

Asistente de IA para tiendas físicas, activado por QR (sin hardware, sin instalación). El cliente escanea el código en tienda y accede a una web app donde puede preguntar por productos, comparar opciones y saber en qué parte de la tienda encontrarlos. El asistente contesta las preguntas **simples y repetitivas**; lo complejo (diagnosticar un problema, armar un trabajo completo) lo manda con un vendedor humano — ver "Preguntas simples, lo complejo al vendedor" abajo.

**Vertical y mercado:** ferreterías, tanto en Estados Unidos como en México.

## Asistente "En línea" — producto aparte (M14, antes "From Home")

Producto separado del asistente en tienda, **independiente del plan**: el superadmin lo prende por tenant. En vez de un QR en el pasillo, el retailer recibe **un solo link con su marca** (`<slug>.altavision.ai`, la raíz del subdominio) para atender a sus clientes **desde casa**: preguntan, arman su carrito y eligen **recoger en tienda** o **envío a domicilio**. Mismo cerebro y mismo `chat.html`; cambia el punto de entrada, el perfil de tienda del prompt y el carrito. Detalle completo en "Asistente en línea (M14)", abajo.

## Tecnología / arquitectura

- **Routing de modelos:** Claude Haiku 5.5 (`agent.model`, desde 2026-10-07; antes Haiku 4.5) como modelo por default, para tool use estructurado y lookup de catálogo (consultas estándar). Env `MODELO_AGENTE=claude-haiku-4-5` regresa al anterior sin desplegar. Por qué 5.5: 1/10 del precio por token ($0.10/$0.50 contra $1/$5) y acepta `tool_choice: "any"` (Sonnet 5.5 no). Cuenta ~27% más tokens con nuestro prompt (tokenizador nuevo, medido con `count_tokens`: 22.3k contra 17.6k) → ~87% menos en la parte de Haiku. Arriba de 100k tokens de prompt cobra 5x (no se modela en `costos.py`: las llamadas andan en ~22-40k). `_stream_kwargs` manda `thinking: {"type": "disabled"}` a **todos** los modelos (4.5, 5.5 y Sonnet 5 lo aceptan). **Rechazos:** Haiku 5.5 trae filtros de seguridad (`stop_reason: "refusal"`; categorías `cyber`, `bio`, `frontier_llm`, `general_harms`) sin respaldo del lado del servidor; `responder_stream` repite esa llamada con `agent.RESPALDO_RECHAZO` (Haiku 4.5, sin esos filtros; decisión del usuario), con el mismo ciclo de intentos que el respaldo de Sonnet. Si también rechaza, el turno cierra como uno sin terminar y el mensaje rechazado no entra al historial (puede venir vacío: un mensaje vacío del asistente es un 400 en cada turno siguiente). `test_rechazo_repite_con_haiku_4_5` lo fija. En la prueba en vivo (2026-10-07: veneno, ácido muriático, thinner, sosa) no hubo ningún rechazo. **Fichas sin páginas no van a Sonnet** (arreglado 2026-10-07): en una tienda **sin fichas** el modelo igual llamaba `consultar_fichas`; regresaba vacío pero marcaba el turno, y el resto se iba con `MODELO_FICHAS` (Sonnet 5, 20x Haiku 5.5): "necesito impermeabilizar mi azotea de 30 m2" costaba ~$0.22 por turno (con 4.5 y con 5.5). Ahora: sin fichas asignadas `consultar_fichas` es error ("esta tienda no tiene guías", `NADA_SIN_FICHAS`) y no marca nada; con fichas, hasta `CONSULTAS_DE_FICHAS` = 3 por turno (decisión del usuario); y el turno pasa a Sonnet solo si alguna consulta trajo páginas (`turno["fichas"]`, no `consulto_fichas`). En vivo, la misma azotea costó $0.013. Espejo en el notebook (sin el ruteo). `test_consultar_fichas` y `test_fichas_con_sonnet` lo fijan. **Effort:** se probó `high` contra `medium` (default de Haiku 5.5) en 5 conversaciones x5: mismas respuestas, ~15% más salida, ~0.2 s más, costo igual; se queda `medium`. **Única excepción (2026-10-01): leer fichas técnicas.** En `responder_stream`, las llamadas que siguen a `consultar_fichas` en el turno (`turno["consulto_fichas"]`) van con `agent.MODELO_FICHAS` (env `MODELO_FICHAS`, default `claude-sonnet-5`; vacía = todo con Haiku, sin desplegar código). Haiku decide si busca en las fichas; Sonnet lee las páginas, escoge pasos y productos y llama `mandar_a_vendedor_con_ficha`/`rendimiento`; el turno siguiente arranca otra vez en Haiku. Por qué: los errores con fichas eran de lectura fina (página equivocada, variante, la frase del agua de la mezcla tomada como rendimiento). **Sonnet 5, no 5.5:** el 5.5 rechaza `tool_choice: "any"` (400), la base del flujo cerrado; Sonnet 5 lo acepta con `thinking: {"type": "disabled"}`. `_WEB_TOOL_TYPES` le da a Sonnet 5 y a Haiku 5.5 las mismas versiones básicas de `web_search`/`web_fetch` que a Haiku 4.5 (el historial trae bloques de búsqueda de Haiku; las `_20260209` sumarían ~2,900 tokens por llamada en Haiku 5.5). Si la llamada con Sonnet falla en la API (`APIStatusError`/`APIConnectionError`, 429 incluido), se repite con Haiku: un modelo nuevo no le reinicia la conversación al cliente. `revisar_cita` va con `agent.model` y sin pensar (con `max_tokens=5`, pensando no alcanzaría a escribir SEGURA). No se espeja en `main.ipynb` (plomería de servidor; el notebook sigue en Haiku 5.5, sin `MODELO_AGENTE` ni respaldo de rechazos). Costo estimado sin medir: un turno de fichas pasa de ~$0.025 a ~$0.05-0.06, más ~$0.06 de escritura del caché de Sonnet cada hora sin turnos de fichas; se ve en `/superadmin/costos` (columna Sonnet). `test_fichas_con_sonnet` lo fija.
- **Prompt caching** sobre el system prompt (descripción del negocio, tono, definición de tools) y, desde 2026-09-26, también sobre el **historial**: `_stream_kwargs` pone un `cache_control` general, así lo ya mandado (resultados de `search_catalog` incluidos, ~1.7k tokens cada uno) se cobra a 10% en cada llamada siguiente en vez de completo. Son 4 marcas con `special_request` = el máximo de la API (`test_cache_del_historial` lo fija). Pasando `MAX_HISTORY` la ventana se recorre y cada turno reescribe el caché (1.25x) — aceptado, no se ha medido que pese. `_una_llamada` loguea `usage` (input, cache_read, cache_write, output) en cada llamada para verlo en Railway. **Duración del caché (2026-09-27):** el `system` completo (`SYSTEM_GENERIC`, `SYSTEM_STORE` y `special_request`) va con `ttl: "1h"`; el historial (marca general), con 5 min. Tools + `SYSTEM_GENERIC` (~14k tokens) son iguales para todas las tiendas, así que el tráfico de cualquiera lo mantiene vivo; lo de la tienda (~400-2,500 tokens) se escribe una vez y se lee con cada cliente, y en una ferretería típica pasan 5-60 min entre clientes (con 5 min se reescribía con casi cada uno; pierde centavos solo con menos de un cliente por hora). El historial se queda en 5 min porque escribe algo nuevo en cada turno: con 1 hora pagaría 2x siempre. La API exige que las marcas de 1 hora vayan antes que las de 5 (`test_cache_del_historial`). Para revisar si sigue conviniendo: huecos entre `user_message` por tienda en `events`. No se espeja en el notebook: su `chat()` ya usa las 4 marcas. El `system` está partido en dos bloques, cada uno con su propio `cache_control`: `SYSTEM_GENERIC` (rol, tono, tools, scope, format — idéntico para cualquier tienda futura) y `SYSTEM_STORE` (nombre, ubicación, idioma, mapa — chico, propio de cada tienda). Ver la sección "Prompt caching multi-tenant" más abajo para el porqué y la receta completa cuando exista una tienda #2. **Ya cachea de verdad**: tools + `SYSTEM_GENERIC` suman ~8.3k tokens (medido con `count_tokens`, 2026-09-24, después de simplificar el prompt), arriba del piso mínimo cacheable de Haiku 4.5 (4096 tokens; Haiku 5.5: 512). Con Haiku 5.5 la llamada de la tienda de prueba mide ~22.3k tokens. Confirmar con `response.usage.cache_read_input_tokens`; si algún cambio al prompt lo tira a 0 de nuevo, el sospechoso es siempre algo variable colándose antes del último `cache_control` (ver "Prompt caching multi-tenant" para el porqué del split).
- **Búsqueda de catálogo:** tool custom que hace retrieval variable, en vez de meter todo el catálogo al contexto. Ver sección "Catálogo" abajo.
- Costos reales se miden con el objeto `usage` de la API, en particular `cache_read_input_tokens`.
- **Costo por conversación** (`costos.py`, solo superadmin en `/superadmin/costos` ← `GET /api/admin/costos`). Cada llamada que cuesta dentro de un turno del chat anota una fila en `costos.TURNO` (un `ContextVar` que `server.procesar_turno` crea y guarda en `api_costos` al terminar el turno, también si hubo timeout): `_una_llamada` y `revisar_cita` (Claude: tokens, caché de 5 min y 1 h, `web_search`), `search_product_image` (SerpAPI) y `embeddings.vectorizar` (Voyage). Fuera de un turno del chat (subida de PDFs, cotizador, notebook, tests) no hay lista y no se anota nada. La ruta y la página separan además `sonnet` (la parte de Claude que se fue en Sonnet, por `detalle->>'modelo'`: las llamadas que leen fichas). Los precios van a mano en `costos.py`: al cambiar de modelo o de plan de SerpAPI (hoy $0.015 por búsqueda, plan Developer; por confirmar), se actualizan ahí. Voyage se cobra a precio de lista aunque caiga en lo gratis. Sin texto del cliente en la tabla: solo tokens y conteos. No se espeja en el notebook (plomería de servidor, como `log_event`).
- **Estadísticas de todos los tenants** (2026-10-06, solo superadmin en `/superadmin/estadisticas` ← `GET /api/admin/estadisticas`, `admin_routes.estadisticas` + `resumir`). Por sesión (una carga de `chat.html`): **escanearon** (evento `scan`, que `/public/config` guarda cuando `chat.html` manda su `session_id` en `s=`; las vistas previas de links no corren JS y no cuentan), **se quedaron / no se quedaron** (escanearon y escribieron o no), **con el vendedor** (`handoff`), **agregaron al carrito**, **compraron** (= la tienda completó la orden, `status='completed'`; decisión del usuario), **carrito sin comprar**, y **ticket promedio** de los que compraron (suma de sus órdenes completadas) y de los que no (el total de su orden sin completar; si nunca la mandaron, lo que traían en el carrito). Para eso `/public/cart` recibe `qty` (cuántas lleva ahora, en `events.results_count`) y `ajuste`: `chat.html` (`reportCart`) avisa también en cada +/- con kind `cart_qty` (aparte de `add_to_cart` para no inflar "Más agregados" de la analítica). Cantidad = el último evento de cada sku en la sesión; los de antes de este cambio cuentan 1 pieza. Precio: catálogo de esa tienda o, si no lo tiene (en línea con catálogo prestado), el de otra del tenant. Escaneos solo desde que se desplegó. Rango en hora del centro de México. `test_estadisticas` lo fija.
- **Onboarding:** exportación de catálogo en CSV/Excel + carpeta de fotos. Para marcas conocidas, imágenes de sitios de fabricantes; para productos sin activos digitales, fotos tomadas durante el onboarding.
- Stack de desarrollo: Python + Anthropic SDK, VS Code con extensión de Jupyter.

## Catálogo

Dos funciones que se confunden fácil. **`load_catalog` NO es un tool** — Claude no la puede llamar, no está en ningún schema, ni sabe que existe. Es una helper que corre una sola vez por sesión. **`search_catalog` sí es el tool**, y es el único que se le expone al modelo.

### `load_catalog(path)` / `parse_catalog(fileobj)` — helper, corre una vez

Lee un CSV del POS y lo normaliza a un esquema interno fijo:
`sku, name, description, category, brand, price, stock, image`.

Desde M3 la lógica vive en **`parse_catalog(fileobj)`** (en `agent.py`), que toma un
archivo ya abierto en modo texto y devuelve `(rows, warnings)` — los warnings son
strings que la pantalla `/admin/catalogo` muestra en amarillo. `load_catalog(path)`
es el wrapper de disco: abre el archivo, llama `parse_catalog` e imprime los
warnings. Lo usan el notebook, `seed_store.py` y `tests.py`; la web app llama
`parse_catalog` directo. `parse_catalog` es plomería de servidor (como
`log_event`) — **no** se refleja en `main.ipynb`, que sigue con `load_catalog`.

El problema real que resuelve: **cada POS exporta headers distintos** (`Código` vs `SKU` vs `Clave`, `Existencia` vs `Qty` vs `Cantidad`, en inglés y en español según si la tienda es de US o de México). La tabla `HEADER_ALIASES` mapea cada variante conocida al campo canónico, sin distinguir mayúsculas ni espacios. Columnas que no reconoce las ignora; columnas que faltan las reporta como warning en vez de tronar.

**Subida por la web (M3):** `POST /api/stores/{id}/catalog` (body = CSV crudo, `text/csv`,
sin multipart). `?dry_run=true` parsea y devuelve preview + warnings sin tocar la DB
— es lo que alimenta el preview antes de confirmar. Sin `dry_run`, `db.replace_catalog`
hace `DELETE + INSERT` de `catalog_items` en una transacción (entra completo o nada) y
sella `catalog_updated_at`. Si el CSV no mapea SKU o no trae filas → **400 con los
warnings y la DB intacta**. `catalog_source` es solo una etiqueta (`csv` | `api`), no
guarda el archivo. `GET /api/stores/{id}/catalog/status` → `{items, updated_at, source,
warnings, sample}`. El caché de `load_store_by_token` (TTL 60s) recoge el catálogo
nuevo solo.

Onboarding de una tienda nueva = correrla, leer los warnings, y si aparece un header nuevo, agregar **una línea** a `HEADER_ALIASES`. No es un detector genérico de esquemas y no debe volverse uno.

Deja el resultado en `CATALOG` (lista de dicts en memoria). `price` sale como `float`, `stock` como `int`; si el export viene sucio conserva el string crudo en vez de fallar.

### `search_catalog(queries, max_results=25)` — el tool

Lee `CATALOG` **desde memoria, nunca el disco**. Esa es la razón de tener las dos funciones separadas: si estuvieran juntas, cada pregunta de cada cliente re-abriría y re-parsearía el CSV completo.

Tres funciones, de adentro hacia afuera:

- **`_ranked(query)`** — busca y ordena **todo**, sin cortar. Keywords sobre `name`, `description`, `category`, `brand` (y la `ficha`), y recuerda qué palabras de la query coincidieron en cada producto. Orden: primero **cuántas palabras** coinciden (más palabras juntas siempre gana: "placa aislante" > "placa"), y solo entre empatados, la **palabra más específica** — la que tienen menos productos, `log(N/productos_con)` — en vez del orden del Excel. Salió con "placa aislante" en producción: 129 placas de apagador empataban con los 9 aislantes y el corte dejaba fuera el aislante para tubo por estar más abajo en el CSV.
- **`search_catalog(query, max_results)`** — una sola query, `_ranked(...)[:max_results]`. Contrato de siempre; lo usan otros módulos y `test_search_catalog`.
- **`search_catalog_queries(queries, max_results)`** — **lo que ve el modelo** como `search_catalog` (schema `search_catalog_queries_schema`). Hasta 4 búsquedas en una llamada: las palabras del cliente primero, luego sinónimos/nombres de tienda (el Styrofoam no dice "aislante" en ningún lado). Reparto de los `max_results` lugares: parte pareja por búsqueda, y lo que alguna no usa se reparte en orden (la primera escoge primero). Un SKU **mostrado** en una búsqueda no se repite en otra — los repetidos se quitan solo de lo mostrado, no de las listas completas. Regresa un grupo por búsqueda: `total`, `mostrando`, `coincidencias` (por combinación de palabras: cuántos hay y cuántos se muestran), `categorias` (top 8 de todas las coincidencias) y `productos` (sin `description`/`brand`/`manual_url`/`ficha` cuando vienen vacíos, ~22% menos tokens; `image`, `price`, `stock` siempre).

Con `total`/`coincidencias` el agente sabe que hay más de lo que ve: `<tools>` le pide explorar lo que no se mostró **en las dos direcciones** — si lo de la palabra específica sirve y hay más, más específico de ese lado; si no sirve pero hay muchos de la palabra común que podrían servir, más específico de ese lado — antes de decir qué hay o qué no hay. `_run_tools` registra **un evento `search` por búsqueda** (`results_count` = `total`), así la analítica no cambió. "Top búsquedas" (2026-10-05) cuenta **una vez por producto en cada conversación**: la primera query de cada turno (las palabras del cliente; las demás son sinónimos del modelo: cinta adhesiva, masking tape…), y de esas, una por primera palabra en la sesión (el cliente afina en turnos siguientes: cinta → cinta masking → cinta masking 1 pulgada). Se muestra lo primero que pidió, lo general; lo específico ya sale en "Más agregados" (decisión del usuario). "Sin resultado" sigue contando todas.

**`diferencias`** (`agent._diferencias`), dentro de cada entrada de `coincidencias`: palabras de los nombres que separan a esos productos entre sí — salen en al menos 2 pero en menos del 80% (tubo, colchoneta, aerosol, cubeta, hidráulico) — sin las palabras de la búsqueda ni relleno del POS (`_NO_DISTINGUEN`). Por combinación de palabras, no del grupo entero: en "placa aislante" las 129 placas de apagador ahogaban a tubo/colchoneta. Se cuenta al buscar, nada se guarda (se descartó enriquecer el catálogo con LLM por errores permanentes). El paso 3 de `<simple_or_complex>` le pide sacar de ahí los tipos por los que pregunta — pregunta por los tipos encontrados, hasta 4, con un chip por tipo; nunca un tipo que no esté en `diferencias` o en los nombres. Costo medido: ~+155 tokens por búsqueda, +101 en system+tools (≈ $0.70 USD por 1,000 conversaciones con caché). Techo: una palabra en un solo producto (STYROFOAM) no cuenta. Leer `diferencias` antes de cualquier pregunta sobre el producto es obligatorio en el paso 3, y todos los ejemplos de preguntas de tipo muestran la llamada a `search_catalog` y lo que trajo `diferencias` — un ejemplo que pregunta sin eso le enseña que es opcional.

**Corrección de dedo: `cutoff=0.85`** en `_ranked`. Con 0.8, los sinónimos que el catálogo no usa caían en la palabra más parecida: "unicel" → "nickel" (0.83, traía monomandos) y "armaflex" → "traflex" (0.80). Los errores reales ("martilo", "espatla", "pintrua") y el catálogo mal escrito ("polisocianurato" → POLISOSIANURATO) quedan en 0.86–0.93. Margen chico: "pintrua" está en 0.86.

**Candado de otro nombre** (`agent._trae_otro_nombre`, en `_run_tools` junto al de `calculate`, espejo en `run_conversation` del notebook): la **primera** `search_catalog` de cada turno regresa `is_error` si ninguna búsqueda trae una palabra que la primera no tenga. En la prueba en vivo Haiku buscaba `["placa aislante", "aislante"]` — cada palabra ya se busca sola, así que eso no agrega nada y el Styrofoam nunca salía. Un conteo de búsquedas no lo habría atrapado (eran dos); por eso se compara por palabras nuevas (normalizadas con `_fold`/`_singular`). Las búsquedas siguientes del turno (línea de producto, explorar) no lo necesitan. El prompt le pide probar como otro nombre la **marca que la gente usa como nombre del producto** (unicel, tablaroca, resistol, rotoplas, armaflex): en 5 corridas de "placa aislante" buscaba por material ("poliestireno") y nunca por marca, y el Styrofoam solo dice "STYROFOAM ... PLACA". Se descartó enriquecer el catálogo con palabras clave generadas por LLM (~$1–2 USD por 9k SKUs, pero los errores quedan escondidos en los datos sin que nadie los revise). Techo conocido: si no existe otro nombre real, el modelo inventa uno de relleno; el filtro "¿es lo que pidió?" de `<tools>` descarta lo que traiga sin relación. `test_primera_busqueda_exige_otro_nombre` lo fija. Los ejemplos de primera búsqueda en `SYSTEM_GENERIC` ya traen otro nombre — un ejemplo que no cumpliera el candado le enseñaría al modelo a chocar con él.

Sin embeddings a propósito. Un catálogo de ferretería se busca por keywords, no por semántica profunda. Si las búsquedas reales empiezan a fallar por typos, el upgrade es `difflib.get_close_matches` (stdlib) antes que cualquier dependencia nueva.

### La división que importa en el prompt

El modelo **sí debe usar su general knowledge** (o web search) para razonar *qué* necesita el cliente: cómo se arregla una llave que gotea, qué material aguanta la intemperie, qué medida de tornillo va. Eso se espera de él.

Lo que **no puede inventar son los productos**: SKUs, precios y existencias salen únicamente de lo que regresó `search_catalog`, nunca de lo que "normalmente" tiene una ferretería. Lista vacía significa que esta tienda no lo tiene — lo dice y ofrece la alternativa más cercana.

El schema usa `strict: true`, lo cual obliga a `additionalProperties: false` en el `input_schema`.

### `show_product_card(sku, texto, descripcion=None, ubicacion=None)` — el tool que pinta la tarjeta

Recibe `sku`, no `nombre`/`precio`/`imagen`. `nombre`, `precio` e `imagen` se sacan de `CATALOG_BY_SKU` (dict `sku -> row`, construido junto a `CATALOG` al cargar) — nunca de lo que el modelo escriba.

La razón es un bug real, no una preferencia de estilo: con el schema viejo (donde el modelo debía retipear `precio` e `imagen` desde el resultado de `search_catalog`), Claude copió una URL de imagen larga y opaca cambiando **un solo carácter** en medio de la cadena (`...pilKOR...` → `...pilZOR...`) — suficiente para que la imagen no cargue, pero invisible al leer la respuesta. No fue una alucinación de producto (el precio y el pasillo sí venían bien) ni un typo evidente; es que un LLM no transcribe una cadena larga sin significado con 100% de fidelidad. Un `sku` (corto, y el mismo que ya tiene enfrente en el resultado de `search_catalog`) no tiene ese problema.

Si `sku` no está en `CATALOG_BY_SKU`, truena con `ValueError` — llega a Claude como `is_error: true` (ver "El loop" abajo) y puede reintentar con el sku correcto, en vez de que el frontend reciba datos huérfanos.

`ubicacion` sigue viniendo del modelo porque no está en el catálogo — se razona contra el mapa de pasillos, no se busca.

### `manual_url` — link a instructivo/ficha técnica, e imagen automática por marca

`show_product_card` también expone `instructivo` (de `row["manual_url"]`) — mismo trato que `imagen`: sale del catálogo por sku, nunca lo escribe el modelo. `CANONICAL_FIELDS` trae `manual_url` desde M3.2; `HEADER_ALIASES` lo mapea si el CSV ya trae una columna (`instructivo`, `manual`, `ficha tecnica`, ...).

Cuando el CSV no trae ni imagen ni instructivo, hay dos mecanismos en cascada, en `parse_catalog` (agent.py) y en `show_product_card` — en ese orden:

1. **`BRAND_URL_TEMPLATES`** (agent.py) — sustitución determinística de `{sku}` en un template de URL por marca, aplicada al parsear el CSV. Nunca la arma el modelo, por la misma razón que `show_product_card` recibe `sku` y no `imagen`: un template de string no tiene el riesgo de transcripción. Solo tiene sentido si el SKU de ESA tienda es el mismo código que usa el sitio del fabricante — hay que confirmarlo a mano por marca (abrir un producto real, ver si el patrón responde), nunca adivinado. Hoy: `truper` (instructivo y, ojo, imagen con un código DISTINTO — el instructivo usa el ID numérico interno de Truper como `14481`, la imagen usa la clave corta del modelo como `BRT-1`, probados por separado, no son intercambiables) y `steren` (solo instructivo). `comex` y `urrea` quedaron fuera: Comex es una SPA que carga todo por JavaScript, no expone URL de producto por código; Urrea sí tiene URL de producto pero exige el slug completo del nombre, no solo el código (`urrea.com/x-8412` da 404 aunque 8412 sea el código real de ese producto) — sin un patrón confirmable sin adivinar, no se agregan.

   Al subir el CSV (`catalog_routes.upload_catalog`), `_check_and_clean_catalog_urls` visita cada `manual_url`/`image` generado (HEAD, con fallback a GET) y **borra el campo si no carga** en vez de guardarlo roto y solo avisar — el product card no debe mostrar un botón o una imagen muerta. Solo avisa cuántos se limpiaron. `seed_store.py` corre el mismo chequeo antes de insertar, para no saltarse esta protección por ser un atajo local.

2. **Búsqueda perezosa de imagen** (`agent.search_product_image`, dentro de `show_product_card`) — si después de lo anterior `image` sigue vacía, se busca la primera vez que ESE producto se muestra a un cliente, y se guarda para siempre. Busca por **marca + nombre** (texto), nunca por SKU — un SKU casi siempre es el código interno del reseller, no significa nada para un buscador externo; buscar por marca+nombre evita depender de si el SKU es "externo" o "interno" (el mismo tipo de ambigüedad que `BRAND_URL_TEMPLATES` sí tiene que resolver por marca). Usa SerpApi (Google Images) si hay `SERPAPI_KEY` en el entorno; sin key, no busca — el catálogo sigue funcionando sin imagen, como siempre. Solo cubre `image`, no `manual_url` (buscar un instructivo específico por texto es mucho menos confiable que buscar una foto de producto; ese caso sigue cayendo en `web_search`/`web_fetch` en el chat).

   Como esto puede tocar la DB (guardar la imagen encontrada para no volver a pagar la búsqueda), `show_product_card` es **async** desde este cambio, igual que `_run_tools` y `tool_funcs`. El guardado no vive en agent.py directo — `persist_image` es un callback opcional (mismo patrón que `log_event`) que `server.py` cablea a `db.update_catalog_image`; el notebook no lo pasa y `show_product_card` sigue funcionando sin él (solo no persiste, busca de nuevo la próxima vez). Este mecanismo es plomería de servidor como `log_event` — no se refleja en `main.ipynb`, que mantiene su propio `show_product_card` síncrono y sin búsqueda de imagen.

   Agrega ~1-3s la primera vez que un producto sin imagen se muestra (la búsqueda misma; el `UPDATE` a Postgres es despreciable) — nunca en turnos posteriores, de esa tienda o de cualquier cliente que pregunte por ese producto después. **Tope de espera (2026-10-02):** la tarjeta espera `IMAGE_CARD_WAIT` (5 s); si SerpApi tarda más, sale sin foto y la búsqueda sigue en segundo plano hasta `IMAGE_SEARCH_TIMEOUT` (30 s) y guarda la foto para el siguiente. En producción una búsqueda tardó 17.8 s y con el timeout único de 5 s se pagaba y se tiraba. El costo se anota antes de pedir (la respuesta puede llegar después de que el turno guardó su costo). Cada salida queda en el log (`imagen: ...`), sin la llave. `test_imagen_lenta_se_guarda_despues` lo fija.

   **Revisor de fotos (2026-10-11).** Salió en producción: «CEMENTO 25 KGS PORTLAND GRIS» (sin marca en el catálogo) se quedó con la foto de un saco CEMEX, el primer resultado de Google, guardado sin revisar. Ahora la búsqueda trae `FOTOS_CANDIDATAS` = 5 y `revisar_fotos` le pasa a Haiku las **miniaturas** de Google (`thumbnail`, https y siempre descargables; con las originales tardó el doble, costó el triple y 4 de 6 no se pudieron descargar). Haiku solo **describe** cada foto (`REVISOR_FOTOS`: marca visible, mismo tipo de producto, si la marca es la del catálogo o una submarca) y el código decide (`_elegir_foto`): **sin marca en el catálogo solo pasa una foto sin marca visible** (decisión del usuario: un producto sin marca se queda sin foto antes que con una ajena); con marca, la de esa marca. Se guarda la `original` de la elegida. Pidiéndole a Haiku "¿cuál sirve?" aceptó CEMEX para un mortero sin marca; describiendo y decidiendo en código, 6/6 (prueba fuera del chat y en vivo). Ninguna sirve o la API falla → sin foto (se vuelve a buscar la próxima vez). Corre dentro de la tarea de segundo plano: una foto que llega tarde también pasa por el revisor. Medido en vivo: búsqueda + revisión 1.6-3.3 s, $0.0152 por producto ($0.015 SerpApi + ~$0.0002 Haiku), una sola vez. Techos: la mayoría de los productos sin marca se quedan sin foto; si la revisión termina después de que el turno guardó su costo, lo de Haiku no se anota; la `original` puede no cargar en un navegador (no se revisa). `test_fotos_revisadas` lo fija.

   **«Fotos de productos» (2026-10-11, admin y superadmin, todos los planes con asistente, sin flag).** Catálogo → «Fotos de productos» (`/admin/catalogo/fotos`, `/superadmin/[tid]/catalogo/fotos`, misma `FotosView`): productos del tenant con su foto, buscador por nombre o SKU, «Incluir productos sin foto», y por producto «Quitar foto» / «Subir foto» (PNG/JPG/WebP, ≤ 900 KB, a Vercel Blob). `catalog_routes.photos_router` (`/api/catalog/photos`; el SKU va en el query o el body, nunca en el path). Se guarda en `catalog_photos` (migración 030) **por tenant + sku** (decisión del usuario: vale para todas sus sucursales y el en línea) y no se pierde al subir el CSV. `db._build_store` la aplica sobre el catálogo (gana sobre el CSV y la búsqueda perezosa) y llena `Store.fotos_fijas`: con la foto quitada (`image` NULL) `show_product_card` no la vuelve a buscar. El chat la ve en ≤ 60 s (caché de la tienda). Las fotos equivocadas que ya se guardaron antes del revisor solo se limpian desde aquí. Pendiente: «Subir foto» contra Vercel Blob real (en local no hay `BLOB_READ_WRITE_TOKEN`).

### Fichas de producto (`<product_facts>`, `guardar_ficha`) — la misma idea, para datos en vez de imágenes

**Desactivado desde 2026-09-24.** `guardar_ficha` salió de `TOOLS`/`tool_funcs` (y de su espejo en `main.ipynb`): en producción nunca guardó ni una ficha (el panel de superadmin mostraba "Sin fichas investigadas") y el modelo inventaba datos igual. `<product_facts>` quedó como "investiga el dato en la ficha de la marca en ESTA conversación", sin guardarlo. La función, `db.upsert_product_fact`, la tabla y `test_guardar_ficha` siguen; reactivar = regresar el schema a `TOOLS` y la entrada a `tool_funcs`. Lo de abajo describe cómo funcionaba.

El nombre de un producto del CSV rara vez dice para qué sirve — "PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS" no dice interior o exterior. Con dos modelos (Haiku y Sonnet) probados en la misma conversación real, los dos recomendaron la pintura exterior para un techo por dentro, porque el nombre no distingue y el catálogo no tenía nada más explícito — no era un fallo del modelo, era falta de dato. `<product_facts>` en `SYSTEM_GENERIC` le dice al modelo cuándo investigar (solo si la elección o la cantidad dependen del dato, nunca para herramientas simples), qué clave buscar por tipo de producto (pintura: `tipo`, `interior_exterior`, `superficie`, `rendimiento`, `manos`, `tiempo_secado`; impermeabilizante, pasta/aplanado, adhesivo/sellador, cada uno con su lista) y dónde buscar en orden: `manual_url` si ya lo trae → `web_fetch` directo, si no, `web_search("<marca> <nombre> ficha técnica")` por la marca exacta, y si no hay nada de la marca, no se guarda nada. Para cifras técnicas (rendimiento, manos) sin ficha de la marca no se da número ni estimación: se manda al vendedor con `<handoff/>` (ver `<quantities>`).

`guardar_ficha(sku, clave, valor, fuente)` es el tool — mismo patrón que la búsqueda perezosa de imagen de arriba, pero por `(sku, clave)` en vez de solo `sku`, y en su propia tabla `product_facts` (`schema/009_product_facts.sql`). Varios datos por producto, cada uno guardado aparte, en vez de un blob de texto — así el modelo puede pedir solo `rendimiento` de un producto sin tener que releer todo lo que ya se sabía de él. La clave es texto abierto (no un enum cerrado) para no tener que tocar el schema cada vez que un producto nuevo necesite un dato que la lista no previó, pero el prompt sugiere nombres fijos (`tipo`, `uso`, `interior_exterior`, `superficie`, `rendimiento`, `presentacion`, `tiempo_secado`, `manos`, `compatibilidad`, `advertencia`) para que no terminen "rendimiento" y "cobertura" como dos datos distintos que dicen lo mismo; `agent._CLAVE_RE` normaliza a minúsculas + guion bajo (`agent._fold` + `re.sub`) antes de guardar.

**La exactitud se exige en dos capas, no solo en el prompt.** El prompt pide que la fuente sea la página de la marca, pero eso es una instrucción, no una garantía — `guardar_ficha` también valida en código: el dominio de `fuente` tiene que coincidir con la marca del producto (`row["brand"]`) o, si el CSV no la trae separada (pasa seguido: "CREST BLUEFENCE MEMBRANA IMPERMEABILIZANTE" no tiene `brand`), con una palabra de 4+ letras del nombre. La comparación es por substring en **cualquier dirección** entre las etiquetas reales del dominio (sin `www`/`com`/`mx`/`org`/...) y esas palabras — no en una sola dirección, porque una marca casi nunca es igual al dominio completo: "ComexPro" (marca) contiene "comex" (dominio real `comex.com.mx`), no al revés. Ver `agent._es_dominio_de_marca` — su docstring documenta un bug real que salió al probar con dominios reales (con "com" sin excluir de las etiquetas genéricas, cualquier `.com` hacía match con una marca que empezara "com...") y el límite conocido que queda (un producto sin marca y con nombre genérico, como "KG. DE YESO", puede coincidir por casualidad con un dominio no relacionado — el respaldo ahí es que el superadmin puede borrar una ficha mal guardada).

**Excepción: Amazon y Home Depot** (`agent._es_tienda_confiable`) también valen como fuente, aunque no sean de la marca — decisión de producto: son confiables para la página del producto exacto. La oficial (ficha, página o tienda en línea de la marca, p. ej. `tienda.urrea.com`) se prefiere en el prompt, pero no se exige. El match es por dominio registrado (`amazon.com`, `amazon.com.mx`, `homedepot.com`, `homedepot.com.mx`), no por etiqueta suelta — `amazon.sitio-falso.com` no pasa. Agregar otra tienda = una palabra en `_TIENDAS_CONFIABLES_RE` (y su espejo en `main.ipynb`). Blogs, foros y cualquier otro distribuidor siguen rechazados.

**Marcas que el match por nombre no alcanza** (`agent._SITIO_DE_MARCA` + `_es_sitio_de_grupo`): mapa a mano de marca → sitio de su ficha oficial. Salió de probar cada marca de `catalog.csv` contra su sitio real; fallaban tres tipos: submarcas cuyo sitio es el del fabricante (Pretul/Volteck/Foset/Fiero/Hermex/Klintek → `truper.com`; Surtek/Foy/Lock/Balta → `urrea.com`; Vinimex/Pro 1000/Real Flex → `comex.com.mx`), dominios que no se parecen al nombre (Square D/Schneider → `se.com`, Black+Decker → `blackanddecker.com`, Philips → `signify.com`, Osram → `ledvance.com`, Tolteca → `cemex`, Apasco → `holcim`) y dominios de 2 letras que `_etiquetas_dominio` descarta (3M/Scotch/Command/Filtrete → `3m.com`). Mismo match por dominio registrado que las tiendas (`_host_es`). Una marca nueva que falle = una línea en el mapa (y su espejo en `main.ipynb`).

`search_catalog` mete los valores de `ficha` al texto donde busca (además de nombre/descripción/categoría/marca), así que una vez que un producto tiene `interior_exterior: interior` guardado, una búsqueda por "pintura interior" lo encuentra aunque el nombre del CSV no lo diga — y cada resultado de `search_catalog` trae su `ficha` completa, así el modelo la lee en vez de volver a investigar. `db._build_store` carga todas las fichas de la tienda en una sola query y las agrupa por sku al armar `Store.catalog`; el notebook (sin DB) no tiene esta carga — sus filas nunca traen `ficha`, así que `row.get("ficha", {})` en vez de `row["ficha"]` en todos lados.

Igual que con la imagen, el guardado es un callback (`persist_fact`, cableado por `server.py` a `db.upsert_product_fact`) — sin él (notebook, tests), `guardar_ficha` sigue validando y actualiza `row["ficha"]` en memoria, solo no persiste. `product_facts.store_id` referencia `stores`, **no** `catalog_items` — a propósito: `catalog_items` se borra completo en cada subida de CSV (`db.replace_catalog` hace `DELETE + INSERT`), y una ficha ya investigada no debe perderse solo porque el retailer actualizó precios. Ese mismo `DELETE + INSERT` SÍ tenía ese bug con las imágenes de búsqueda perezosa antes de esta entrega — `db._con_imagenes_viejas` (función pura, sin DB) ahora las preserva: `replace_catalog` lee `sku -> image` de lo que había antes del DELETE, y las usa donde el CSV nuevo trae la imagen vacía.

**Solo el superadmin las ve y corrige** — `GET`/`DELETE /api/admin/stores/{sid}/fichas` (mismo router de `admin_routes.py`, ya colgado de `require_superadmin`), pantalla en `/superadmin/[tid]/catalogo` (`fichas-view.tsx` + `fichas-actions.ts`, mismo patrón cliente/Server Action que `upload-form.tsx`/`actions.ts` en esa misma carpeta). Va en todos los planes con asistente, sin feature nueva en `plans.py` — mejora la calidad del producto base, no es un feature que se venda aparte.

Pendiente, fuera de esta entrega: un script de superadmin que investigue por adelantado los productos de más demanda (top skus por `search`/`card_shown` en `events`) o las categorías donde equivocarse sale caro (pintura, impermeabilizantes, adhesivos, selladores), para no depender solo de que un cliente real dispare la búsqueda perezosa.

### Fichas técnicas en PDF (`consultar_fichas`, `mandar_a_vendedor_con_ficha`) — M13

Distinto de las "Fichas de producto" de arriba (datos sueltos que el modelo investigaba en internet):
aquí son los PDFs del fabricante, que sube el superadmin en `/superadmin/documentos` y asigna **por
tienda** en `/superadmin/[tid]/catalogo`. Todos los planes. Nunca deciden qué productos hay: un
producto que sale en una ficha solo existe en la tienda si `search_catalog` lo encuentra.

- **Chunk = una página.** `documentos_routes.extraer_paginas` (pdfminer.six — con pypdf los títulos salían todos arriba de la página, lejos de su sección) + `limpiar_paginas` (quita
  las líneas repetidas en ≥50% de las páginas, contando los números como iguales: "Pág. 3 / 5").
  El superadmin revisa y corrige el texto de cada página antes de guardar: ese texto es lo que lee
  el modelo y contra lo que se verifican las citas. Página vacía = no se guarda, pero las demás
  conservan su número (el link abre el PDF en esa página). Sin OCR.
- **Búsqueda híbrida** (`db.buscar_fichas`, 2026-09-27). Con 2 fichas bastaba el full-text de
  Postgres (97%); con las 49 de Retex bajó a 37%: vocabulario distinto ("manchas blancas" vs
  "salitre") y palabras comunes repartidas en todas las guías. Hoy junta varios rankings con
  reciprocal rank fusion (`_mezclar`, k=60), todos en paralelo:
  - **palabras**: `tsvector` en español (título pesa más que el texto), términos en OR, `ts_rank_cd`;
    acentos fuera con `agent._fold` (sin `unaccent`). Pega en nombres exactos y números.
  - **significado**: vectores de Voyage (`embeddings.py`, `voyage-4`, 1024 dim, título + texto de
    la página). Se calculan al subir la ficha y se guardan en `documento_paginas.embedding`
    (`bytea`, migración 012); la similitud se calcula en Python sobre las páginas de la tienda, en
    memoria 60 s (`_vectores_de_tienda`) — sin `pgvector`. Con miles de páginas por tienda, pasar a
    `pgvector`. Costo: ~$0.01 por ~50 fichas una vez (dentro de lo gratis de Voyage) y ~$0.000001
    por búsqueda. Sin `VOYAGE_API_KEY` o si Voyage falla, solo palabras. Voyage sin método de pago
    limita a 3 peticiones y 10k tokens por minuto: en producción hace falta la tarjeta.
  - **Con la consulta del modelo Y con la frase del cliente tal cual** (`turno["mensaje"]`): en el
    eval Haiku cambió "sellotex" por "Selloflex"; la frase del cliente lo conserva. La frase sola
    daba 83%: reescribir la búsqueda casi no aporta; lo que suma es que el modelo elija la guía.
  - **Productos exactos**: los nombres de producto que dijo el cliente suman un ranking por palabra.
  - **Empujón por guía** (`guia` en `consultar_fichas`, `EMPUJON_GUIA`): el modelo nombra la guía
    que cree que aplica y sus páginas suben, sin descartar las demás. Como *filtro* (primera
    versión) Haiku escogió la guía equivocada 3 de 3 veces en una pregunta y la página se perdía.
  - `eval_fichas.py` (41 preguntas, califica por contenido: la página tiene que traer el dato, o
    ser de la guía correcta en síntomas; cachea las consultas de Haiku en `eval_fichas_cache.json`
    para re-calificar gratis): **híbrida + guía + frase + productos: 93% y 90%** en dos corridas
    (~260 ms por búsqueda). Detalle en `eval_resultados.md`.
  - **Se probó y se descartó partir por secciones** en vez de páginas: gana los datos que están en
    un solo párrafo (Aquaplug, 30–45 s) y pierde otras preguntas; en promedio igual. En catálogos de
    producto (Protexa, Aquaplas, EMMSA) cada página ya es un producto.
- `<fichas_disponibles>` en `<store_profile>` lista solo "marca — título" (sin ids que copiar). Sin
  fichas asignadas, el bloque no existe y el prompt de la tienda queda byte por byte igual (su caché
  no se rompe).
- **El schema de `consultar_fichas` no trae un ejemplo concreto de búsqueda.** Traía "manchas
  blancas → salitre eflorescencia humedad muro" y Haiku lo copiaba (metía "salitre" en preguntas de
  cisterna): el acierto bajó a 90% en una corrida. Misma lección que "Ejemplos en el system prompt".
- **Síntomas y trabajos: primero las fichas, después el vendedor** (decidido 2026-09-27). En una
  tienda con fichas, `mandar_a_vendedor(diagnostico)` sin `consultar_fichas` antes en el turno se
  rechaza (`turno["consulto_fichas"]`) — con solo el prompt, Haiku se saltaba las fichas 2 de 5
  veces. Además la regla "Complex" de `SYSTEM_GENERIC` decía "right away, without searching" y le
  ganaba al bullet de las fichas; se reescribió. Sin fichas asignadas, nada cambia. Y si en el turno
  ya eligió una página (`turno["ficha_elegida"]`), rendirse con `mandar_a_vendedor` también se
  rechaza: en vivo encontró la página, falló dos veces las citas y mandó al cliente sin guía. Si no
  encuentra ninguna guía que aplique, el vendedor normal está bien (decisión del usuario).
- **Aviso de producto** (`_aviso_de_producto`, en `consultar_fichas`, una vez por turno). Si el
  cliente nombró un producto de las fichas y la búsqueda lo deja fuera, o la guía que eligió el
  modelo es de otro producto que se escribe parecido (SELLOTEX vs SELLOFLEX: 0.82 de parecido), error
  y el modelo corrige. Los nombres de producto salen de las fichas: `documentos_routes.productos_de_ficha`
  (palabras en MAYÚSCULAS dentro de oraciones normales y casi siempre en mayúsculas en esa ficha; en
  `documentos.productos`, migración 013). Se probó sumar las palabras "distintivas" del catálogo de
  la tienda y con un catálogo chico casi todas lo eran: el aviso saltó en 13 de 41 preguntas por
  "agua", "piso", "jardín". Sin "parecidos" para el cliente ("primera" se tomaba por PRIMER); solo
  singular/plural. Con esto, 3–4 de 41 preguntas del eval, casi todas el caso real de Sellotex.
  Techo: supone que la marca escribe sus productos en mayúsculas.
- **`preguntar_guia`** (tool final): cuando la búsqueda trae varias guías que podrían ser el caso y
  el cliente no dijo cuál ("tengo humedad": muro, techo, sótano), pregunta "¿Cuál se parece más al
  tuyo?" con un botón por guía y "No estoy seguro". Opciones: títulos de guías asignadas a la tienda,
  validados en código (2 distintas o más, y haber consultado las fichas en el turno). Primero solo
  valían las del top 3 de la búsqueda y en vivo eso rechazó opciones buenas y terminó ofreciendo
  "Nivelación de Pisos" para una humedad.
- **`mandar_a_vendedor_con_ficha`** (tool final, sin `strict` por los acentos): lo que ve el
  cliente lo escribe el código (textos en `FICHA`): una línea que presenta la guía (`messages`: "La guía del fabricante indica que se tienen que usar estos.{nota} Si quieres ver más instrucciones de aplicación, revisa la guía:"; sin citas, "Para esto te conviene hablar con uno de nuestros vendedores…" porque no hay aviso), y aparte
  la tarjeta de la guía (`guia`, armada por `_guia`: `titulo`, `fuente`, `citas`, `aviso`, `url`,
  `tarjetas`). `chat.html` (`renderGuia`, handoff de diseño 5a, 2026-09-27) la pinta como tarjeta
  neutra. **Desde 2026-10-01 el cliente ya no ve las citas, la nota de riesgo, el aviso ni el
  renglón "Lo que necesitas:"** (decisión del usuario): solo la línea de arriba, el encabezado que abre
  el PDF en la página y las tarjetas. El backend no cambió: las citas se siguen pidiendo, verificando
  y revisando, y deciden las tarjetas; `chat.html` solo deja de pintarlas cuando la guía trae `aviso`
  (en `rendimiento` no trae aviso y la cita, que es la respuesta, sí se ve). Con citas y **sin ninguna
  tarjeta** (ni de la tienda ni de «pídelo en mostrador») la línea es `FICHA["intro_sin_tarjetas"]`: "No
  encontré estos productos en el catálogo, pero aquí está la guía… habla con un vendedor". Cada tarjeta
  lleva en `texto` la frase que escribe el modelo (`descripciones`, sku → qué es y para qué sirve aquí;
  opción B del usuario, texto libre): `_descripcion` la quita sin error si trae precio/garantía
  (`_texto_prohibido`), números (un rendimiento) o pasa `LARGO_DESCRIPCION` (150). Techo: el modelo puede
  describir un uso que la guía no dice; nada lo revisa.
  `_lineas_guia` la pasa a texto para el historial. Mismo evento `handoff`; las tarjetas cuentan
  como `card_shown`.
  - **Varias páginas y solo los pasos que aplican** (2026-10-01). Caso real: "tengo humedad en mi
    casa" → «Humedades y Salitre» mostró solo la capa base (pág. 2); la 2a capa (SELLOTEX BLANCO) y el
    acabado (SELLOTEX U.H.) están en la pág. 3 y la tool aceptaba una sola página y 2 citas. Ahora
    `pagina` es donde abre el PDF y **cada cita puede estar en cualquier página de ese `documento_id`
    que trajo `consultar_fichas`** (el código busca en cuál; con la guía elegida la búsqueda ya trae
    sus págs. 2, 3 y 5). `MAX_CITAS` = 4. El prompt pide citar **solo los pasos que aplican al caso del
    cliente** (sin "si hay grietas…" si no las mencionó; decisión del usuario: no todos los productos
    de la guía). Una cita de otra guía es error. `fuente` dice "págs. 2 y 3" (`FICHA["fuente_varias"]`)
    y el PDF abre en la primera citada. Las variantes (`_variantes_dudosas`) se comparan contra el
    texto de las páginas citadas.
  - **Tope de búsquedas en turnos de fichas** (`_tope_de_busquedas`, en el `search_catalog` de
    `tool_funcs`; espejo en `run_conversation`). Después de `consultar_fichas`, `BUSQUEDAS_CON_FICHA` = 2
    llamadas a `search_catalog` en el turno (con listas, hasta 8 búsquedas); la tercera regresa error
    ("lo que no salió, la tienda no lo tiene: termina con lo que encontraste"). Las búsquedas de antes
    de consultar y los turnos sin fichas no tienen tope: el modo normal sigue explorando (decisión del
    usuario). Por qué: los productos los nombra la guía con su nombre exacto; están en el catálogo o
    no. En producción («Impermeabilización de losas Selloflex Thermo»: la tienda solo tenía CONCREPATCH)
    Sonnet buscó 9 veces SELLOFLEX/CONCRETEX/SELLORETEX con otras palabras hasta acabarse `MAX_TURNS`.
    El prompt de fichas (schema y `SYSTEM_GENERIC`) pide buscar todos en una lista y no rebuscar.
    **Respaldo:** si el turno se acaba las vueltas sin elegir página pero `consultar_fichas` trajo
    páginas, va la primera con su link y el vendedor (`intro_sin_citas`), no "No pude completar la
    búsqueda". `test_tope_de_busquedas_con_fichas` lo fija.
  - **`nota`** (opcional, 2026-10-01): una frase del modelo que entra en la línea de arriba (`{nota}`
    en `FICHA["intro"]`), para cuando la guía da una elección o condición ("usa SELLOTEX R si el muro
    escurre agua; si no, el GRIS" — sin ella la línea fija decía que se necesitaban los dos). Texto
    libre como `descripciones` (`_frase_libre`: sin precio, garantía, números ni más de 150
    caracteres) y además **se quita si nombra un producto que las citas no nombran** (`_nota`, con
    `_productos_del_cliente`): explica la guía, nunca agrega un producto. Salió de que en la ferretería
    pedían ACRYLTEX (aditivo) para humedad; la guía de humedad no lo pide (sí Fuentes, Jardineras,
    Estanques y Losas). Techo: una nota puede explicar mal una condición; nada lo revisa.
  - **Citas y no resumen**: `_cita_en_pagina` busca la cita en el texto guardado sin acentos,
    mayúsculas, saltos de línea ni tipo de comillas, y tolera errores de copia (≥`SIMILITUD_CITA`
    0.95 con un tramo de la página: en vivo Haiku escribió "desaprender" por "desprender"); se
    muestra el tramo del PDF extendido a palabras completas, nunca lo que escribió el modelo. Un
    resumen solo se podría revisar con otra llamada al LLM. Más de 300 caracteres tiene su propio
    error ("cita solo una parte"): las frases de Retex son largas y "no está en la página" hacía
    que reintentara la misma frase. Si la cita es de OTRA guía que salió en la búsqueda, el error
    dice de cuál.
  - **Revisor de citas** (`revisar_cita`, `REVISOR_CITAS`): una llamada corta a Haiku por cita
    (~$0.0005), "¿leída sola puede llevar al cliente a algo peligroso?" (ácidos, solventes, gas,
    electricidad, calor, demoler). Salió de probar: con solo el prompt de `citas`, Haiku citaba el
    paso del ácido muriático 2 de 3 veces en "tengo salitre" — es la única frase de la página que
    dice "SALITRE". Sin listas de palabras (decisión del usuario: no escalan con cientos de PDFs).
    Ejemplos sacados de las fichas de Retex; eval con 18 frases fuera de los ejemplos (otras marcas y
    otros riesgos): 18/18 después de aceptar herramientas de mano como seguras (el cepillo de
    alambre salía riesgoso). Lo que no sea exactamente "SEGURA" cuenta como riesgosa, y si la API
    falla se manda sin citas. Techo conocido: es cauteloso ("ranurar la grieta" salió riesgoso).
    **Desde 2026-09-29 una cita riesgosa ya no se rechaza: se muestra con una nota en rojo debajo**
    (`FICHA["riesgo"]`: «Este paso puede ser riesgoso. Es mejor que lo haga un profesional.»;
    `guia["riesgosas"]` = índices, `chat.html` `.guia-riesgo`). Decisión del usuario: muchas frases
    riesgosas son justo la advertencia útil, y rechazarlas gastaba intentos (en vivo, el tercer intento
    traía una buena y una riesgosa y el cliente se quedó sin citas ni tarjetas). Sabiendo que el paso
    del ácido muriático en «tengo salitre» sale, con la nota. Log: `cita riesgosa (se muestra con nota)`.
  - **Tarjetas** (`skus`): solo productos que salieron del `search_catalog` del turno y que **las
    citas** nombran (`_nombrado_en_pagina` contra el texto de las citas; hasta 2026-09-28 era contra
    la página y en vivo salían tarjetas de SELLOTEX junto a citas del cepillo y del AQUAPLUG, porque
    la página lo nombraba en otro paso). Sin citas, sin tarjetas. Nombrar = una palabra del nombre que
    sale en las citas (`_misma_palabra`, ver abajo) y es distintiva en el catálogo
    (≤ max(5, 1%) de los productos: "SELLOTEX" sí, "gris" no). Si las citas distinguen variantes del
    mismo producto (dicen GRIS y el catálogo tiene GRIS y BLANCO), la tarjeta tiene que ser la variante que nombran; si no
    las distingue (saco/cubeta), pasan todas. Sin cantidad: la confirma el vendedor. Una tarjeta que
    no cumple **se quita sin error** — rechazarla gastaba los intentos de las citas y 2 de 5
    respuestas se iban sin citas. La primera `search_catalog` del turno no necesita "otro nombre"
    si ya hubo `consultar_fichas`: los nombres de una ficha ya son del producto.
  - La página tiene que venir de `consultar_fichas` en el mismo turno (`turno["fichas"]`). Una cita
    rechazada = error y el modelo corrige; al `RECHAZOS_ANTES_DEL_RESPALDO` intento se manda sin
    citas (con las tarjetas), o como `mandar_a_vendedor` si ni la página es válida — ir al vendedor
    nunca se bloquea. Cada rechazo y cada tarjeta descartada queda en el log (`cita rechazada`,
    `tarjeta descartada`) para medir en producción.
  - Prueba en vivo final (2026-09-27, tienda local con 3 productos Retex): 3/3 con citas útiles,
    sin el ácido, tarjetas correctas.
- **El PDF vive en Postgres** (`documentos.pdf`, `bytea`) y lo sirve `GET /public/documentos/{id}.pdf`
  (público: son fichas que el fabricante ya publica). No en Vercel Blob: así se prueba igual en local.
  Revisar el espacio de la base en Railway si se suben muchos catálogos grandes.
- **Subida directa a Railway, hasta 50 MB.** Una Server Action en Vercel acepta ~4.5 MB por petición
  y los catálogos pesan hasta 24 MB (Protexa). El navegador pide un ticket (`ticketDeSubida` →
  `POST /api/admin/documentos/ticket`, superadmin) y manda el PDF directo al backend en el header
  `X-Upload-Ticket` (`documentos_routes.subida_router`, `auth.require_superadmin_o_ticket`). Ticket
  HMAC (`UPLOAD_TICKET_SECRET`), vence en 15 min, solo sirve para subir fichas. Sin la variable se
  usa un secreto al azar por proceso (sirve con una sola instancia). Requiere que el dominio del
  dashboard esté en `ALLOWED_ORIGINS` y que `API_URL` de Vercel sea la URL pública del backend.
- **Candados de garantía y precio** (decisión del usuario, 2026-09-27). Las tablas de los catálogos
  salen desarmadas (Protexa: "3 años 3 años 4 años" sin decir de qué variante), así que:
  - **Garantía:** si el mensaje del cliente la menciona, `responder_stream` manda con un empleado
    (`VENDEDOR["garantia"]`) **sin llamar al modelo**. Y `_texto_prohibido` rechaza "garantía" en el
    texto de las tarjetas y en las citas de fichas.
  - **Precios:** el único precio es el del catálogo, en la tarjeta (`show_product_card` lo saca por
    sku). `_texto_prohibido` rechaza "$número", "precio", "pesos", "MXN", "USD" en el texto de las
    tarjetas y en las citas: los catálogos de marca traen su propio "precio de lista".
- **Pendiente (después del piloto): citas sin contexto.** Una cita puede empezar con "Este
  tratamiento consistirá…" sin decir de qué sección es ("II.- Fallas superficiales en concreto y/o
  aplanado"), y el cliente no sabe a qué tratamiento se refiere. Opciones: pedir en el prompt de
  `citas` frases que se entiendan solas, o mostrar el título de la sección arriba de la cita.
- **Aviso de tarjetas que faltan** (`_faltan_en_tarjetas`, 2026-09-27). El modelo escogía los
  `skus` y a veces dejaba fuera productos que la cita nombra (Cisternas pág. 3: AQUAPLUG sin SELLOTEX
  GRIS), o ni buscaba en el catálogo ("mi alberca pierde agua": 3 de 4 veces sin tarjetas). Ahora, si
  una cita nombra un producto (palabra de `_vocabulario_de_productos`) que la tienda tiene
  (`_nombrado_en_pagina` contra las citas: GRIS sí, BLANCO no) y ningún sku elegido lo trae, error
  con la lista (hasta 10) y el modelo escoge. Una vez por turno (`turno["aviso_tarjetas"]`), no gasta
  intentos de citas y lo listado cuenta como buscado (`turno["sugeridas"]`). Log: `tarjetas que faltan`.
  **Desde 2026-10-02 el mismo aviso también revisa las páginas citadas completas** (todas, si citó
  varias; renglón `en las páginas` del log): productos que esas páginas nombran, la tienda tiene y
  las citas no. En producción («Fuentes y Espejos de Agua») citó "aplicar SELLOTEX GRIS" y no la frase
  de la mezcla ("+ 2 lts de ACRYLTEX"), y el aditivo no salió ni con Sonnet: el modelo elige qué citar
  y la frase de preparación no le parece "un producto a usar". Contra la página y no contra "el paso"
  porque cada marca escribe sus pasos distinto. El código **no pone tarjetas**: el aviso le pide al
  modelo que, si el producto se usa en el caso del cliente (mezclar, preparar, aplicar), cite la frase
  y agregue el sku; si no aplica, lo deja fuera. Hasta 10 por aviso. Solo productos con nombre (palabra
  del vocabulario de productos): un "aditivo" genérico sin nombre no se busca (decisión del usuario).
  Costo: una llamada más (~$0.02 con Sonnet) cuando salta. Prueba en vivo (2026-10-02, $0.32 en 5
  turnos): fuente, jardinera y azotea salen con ACRYLTEX; humedad (la guía no lo pide), sin él.
  `test_aviso_de_productos_en_la_pagina` lo fija.
  En el mismo aviso, **variante dudosa** (`_variantes_dudosas`): la tarjeta no trae la variante que
  la cita escribe después del producto (palabras en MAYÚSCULAS, `_variante_en`; U.H. = "uh"). En
  producción la cita decía SELLOTEX "R" y salieron G GRIS y UH FINO GRIS: el filtro de página ignora
  letras sueltas y la página decía GRIS en otro paso. Se compara con las citas (la página solo si no
  nombran el producto) y el aviso lista las variantes de la tienda; si ninguna es, el modelo quita la
  tarjeta. Techo: supone variantes en mayúsculas. Ajustes tras la prueba en vivo (2026-09-28):
  - **Regla de palabras** (`_misma_palabra`, 2026-09-29; la usan todos los filtros de tarjetas y
    avisos). La ficha escribe la palabra completa; solo el catálogo abrevia. Una palabra de la ficha
    es la del catálogo si: (1) es igual, en singular o plural; (2) el catálogo la abrevió: es el
    principio y se parecen ≥ `PARECIDO_DE_DEDO` 0.85 (SELLOT = SELLOTEX, 0.86; SELLO no, 0.77);
    (3) error de dedo: se parecen ≥ 0.85 y esa forma sale en un solo nombre del catálogo (SELOTEX sí;
    SELLOMEX, 0.875, sale en varios productos: es otro producto); (4) solo para variantes (lo que va
    después del producto): letras en orden, 3+ letras y misma primera letra (BCO = BLANCO; G no es
    GRIS). Nunca al revés: con el prefijo en las dos direcciones, el «con» de «con AQUAPLUG» contaba
    como CONCREPATCH (en vivo). Abreviatura y error de dedo van marcados en el aviso para que el
    modelo los revise. Techos: una errata de la guía (PLSTITEX) no se reconoce si el nombre correcto
    sale en varios productos; una abreviatura que se salta letras en el nombre del producto (no en la
    variante) tampoco.
  - **La variante más cercana** (`_de_mas`): de las que traen lo que dice la guía, pasa la que tiene
    menos palabras de más. Con «SELLOTEX GRIS», G GRIS sí (le sobra «g») y UH FINO GRIS no.
  - **Después del aviso, el código decide**: en vivo el modelo cambió la cita en vez de la tarjeta y el
    UH FINO pasó. Ahora, si tras el aviso sigue mandando otra variante, esa tarjeta se quita sin error
    (log `tarjeta descartada (otra variante, después del aviso)`).
- **Pendiente: encabezados de tabla que son imagen.** En Protexa (pág. 20, Shield F.V.) los
  títulos de columna ("Garantía", "Espesor", "Color") están dibujados como imagen; solo "Refuerzo"
  es texto. Las filas salen bien (`3 años | F.V. | 3.0 mm | Blanco`), pero sin saber qué es cada
  columna. Por ahora: el superadmin escribe la fila de encabezados en la vista previa al subir la
  ficha. Opciones si hace falta automatizarlo: leer esa página como imagen con Claude al subir, u OCR.
- **Listas de precios no son fichas** (Urrea, Dica): tablas de código/precio que se buscan mal y
  traen precios de la marca, no de la tienda. No subirlas.
- `buscar_fichas` es un callback más de `server.py` (`_fichas_finder`), como `buscar_orden`: el
  notebook no tiene DB, su `consultar_fichas` regresa `[]` (con `store_documentos = []`), pero valida
  igual en `mandar_a_vendedor_con_ficha`.
- **Rendimiento con la ficha: `elegir_producto` + `rendimiento`** (tools finales, 2026-09-28). Salió en
  producción: "¿cuánto rinde un adhesivo kleb?" → `consultar_fichas` → `responder(saludo)` 3 de 3
  veces ("¡Hola! ¿Qué producto buscas?"): no había camino para dar un rendimiento más que el `texto`
  libre de la tarjeta, sin candado sobre el número. Decisión del usuario: plantilla + la frase del PDF,
  nunca el número en el `texto`; solo con fichas PDF (sin ficha de la marca, `<quantities>` sigue como
  antes: web + tarjeta).
  - **`elegir_producto(skus)`**: varios productos pueden ser el que pregunta (5 adhesivos KLEB). "¿Cuál
    de estos es? Toca «Calcular este» en el tuyo." + tarjetas sin texto con `accion: "calcular"`:
    `chat.html` (`buildCalcButton`) pone «Calcular este» en vez de «Agregar», y el botón manda
    "Calcular: <nombre del catálogo>". Skus del `search_catalog` del turno, 2 o más.
  - **`rendimiento(sku, documento_id, pagina, cita, area?, manos?, unidad?)`**: sin `area`, "Esto dice
    la guía de <marca> sobre cuánto rinde:" + la caja de la guía con la cita (`_guia(..., aviso=False)`:
    el aviso es para pasos de aplicación) + la tarjeta + la pregunta del área (`UNIDADES`, en `despues`:
    `_fin`/SSE/`chat.html` la pintan abajo de la tarjeta). Con `area`, "Para 30 m² necesitas 2, según la
    guía de <marca>:" + la caja + la tarjeta con «Agregar 2».
    **La cuenta la hace el código, no el modelo** (`_cuantos`, 2026-09-28): en vivo Haiku dividió 30 m²
    entre "1.25 kg/m2" y dio 24 sacos en vez de 2 — el candado de entonces (la cuenta usa un número de la
    cita) hasta lo empujó a ese 24. La operación sale de la unidad de la cita (`_rendimientos`, tabla
    cerrada `UNIDADES_MEDIDA`: área, longitud, peso, volumen, galón — no crece con el catálogo): producto
    por área (kg/m²) → área × consumo (extremo alto del rango); área por producto (m²/L) → área ÷
    cobertura (extremo bajo); área por presentación (m² por saco) → ya son unidades; "por saco de 20 kg"
    se convierte con lo que trae el producto; "por mano/capa" → × `manos`. Lo que trae el producto sale
    del nombre (`_presentacion`: "25 KG", "19 LTS"; "1801 GALON" = 1 galón, el 1801 es la clave). El galón
    no se convierte a litros (4 L en pintura de México). Si la unidad no deja hacer la cuenta, o el nombre no
    dice cuánto trae en esa unidad: la cita + "pregúntale a uno de nuestros vendedores" (handoff), nunca un
    número. Techo: "m² por saco" sin tamaño supone que el saco de la ficha es la presentación del producto;
    el espesor ("a 3 mm") no entra en la cuenta, solo se ve en la cita.
    Candados: la página salió de `consultar_fichas` **en la conversación** — las del turno o las del
    historial (`_paginas_leidas` → `turno["fichas_previas"]`; la url se rearma con `_pdf_url`, que se
    movió de `db.py` a `agent.py`), así el turno del cálculo no vuelve a leer la guía; la página nombra el
    producto (`_nombrado_en_pagina`); la cita está en la página (`_cita_en_pagina`), trae un rendimiento
    (número pegado a m² o metros: en vivo citó "adicione de 4.5 a 5.5 litros de agua" como rendimiento
    del KLEB CERÁMICO), no es prohibida y pasa el revisor; **es de este producto y su variante**, con los
    mismos candados que las tarjetas de `mandar_a_vendedor_con_ficha` (`_nombrado_en_pagina` contra la
    cita si nombra un producto, `_variantes_dudosas` con el aviso una vez por turno) — en vivo citó
    "SELLOTEX BLANCO, a razón de 1 kg/m2" para el G GRIS; aquí la tarjeta no se puede quitar, así que se
    rechaza la cita. `area` y `manos` tienen que ser números que escribió el cliente
    (`_numeros_del_cliente`, sin los de "Calcular: <nombre>"). Cada rechazo cuenta en `rechazos_citas`; al
    tercero, `mandar_a_vendedor(sin_dato)`.
  - **`preguntar_cantidad`**, dos candados: (1) el producto se buscó en este turno **o en uno anterior**
    (`busco_antes`, del historial) — con «Calcular este» se buscó en el turno anterior y el candado, que
    solo veía el turno actual, lo rechazaba; (2) si en el turno se leyó la ficha del producto que pide el
    cliente (sus palabras de producto salen en la página), se rechaza: la medida la pide `rendimiento`,
    que solo pregunta si la ficha trae el dato. En vivo, con KLEB, preguntó los m², el cliente midió y
    luego le dijo que la ficha no traía el rendimiento.
  - **Candado de saludo** (`responder`): `saludo` después de `search_catalog` o `consultar_fichas` en el
    turno se rechaza — si buscó, el cliente preguntó por algo.
  - El log de Railway ahora trae el input también en `tool <nombre> ok | input=...` (antes solo en los
    rechazados): sin eso no se veía qué `motivo` había mandado el modelo.
  - Prueba en vivo (2026-09-28, Sucursal Centro local: 48 guías Retex + las 4 fichas KLEB subidas con
    `crear_documento`, búsqueda híbrida real, catálogo de Materiales Américas; ~$0.49 en 4 corridas):
    Sellotex 30 m² → 2 sacos y 50 m² → 3, Niveltex "25 kg por cada 5.5 m2" 20 m² → 4, "hola, cuánto rinde
    el sellotex gris?" sin saludo y con la variante correcta. Las tablas de rendimiento de las fichas KLEB
    son imagen: el texto no trae cifras y la respuesta es `sin_dato` (el superadmin tendría que escribir la
    tabla al subirla).

## `web_search` — server tool

La otra mitad de esa división, ahora explícita. Es un **server tool** de Anthropic: se declara y ya. Lo ejecuta el servidor, no hay función local que escribir ni bloque `tool_use` que despachar — sus bloques son `server_tool_use` y `web_search_tool_result`, y llegan ya resueltos dentro de la misma respuesta.

Cubre el paso *anterior* al catálogo: cuando el cliente trae un problema y no un producto ("I want to hang this, what do I use?"), averigua **qué** se necesita — qué anclaje aguanta ese peso, qué broca va en ese material. Después `search_catalog` averigua si esta tienda lo tiene. Ese orden no se invierte — **excepto** cuando el dato depende del producto exacto (cuánto rinde ESTA pintura): ahí `search_catalog` va primero para saber marca/producto, y la búsqueda web es por ese nombre + marca, no una query genérica ("cuánta pintura necesito") que solo trae promedios de blogs.

Se probó en vivo (turno real contra la API, no mockeado) que declarar el tool y pedirle "no inventes" no basta: en una prueba, Claude sí llamó `web_search`, sí encontró la página real de la calculadora de Comex, y aun así contestó con un rango genérico ("12-15 m²/litro") que no citaba ninguna de las fuentes que había leído — sintetizó un promedio plausible en vez de citar el número real. Por eso `SYSTEM_GENERIC` tiene un bloque `<grounding>` aparte: todo número que se le da al cliente (precio, stock, rendimiento, carga, tiempo de secado, medida) tiene que salir señalablemente de un resultado de tool de ESE turno — nunca promediar/redondear varias fuentes en una cifra que ninguna dijo, eso sigue siendo inventar aunque haya habido una búsqueda real de por medio.

Sin `allowed_domains` a propósito — búsqueda abierta. Antes estaba acotada a fabricantes de fijaciones/herramienta/adhesivos, pero esa lista fija se queda corta apenas el catálogo trae otra vertical (pintura, ComexPro, ningún dominio de pintura estaba en la lista) y no escala a tienda nueva con otras marcas sin tocar código. En su lugar, `<web_search_sources>` en `SYSTEM_GENERIC` lista dominios preferidos por tema — sesga la búsqueda sin restringirla. El trade-off: más superficie para contenido de baja calidad o inyección de prompt vía páginas arbitrarias; se acota en que el resultado de `web_search` solo informa razonamiento, nunca precio/SKU/stock — eso sigue viniendo únicamente de `search_catalog`. `max_uses: 5` por conversación. Se cobra aparte (~$10 / 1000 búsquedas) más los tokens del contenido que regresa, así que el prompt dice explícitamente cuándo *no* buscar: el disparador es "de esto depende que no se caiga de la pared o que el cliente compre la cantidad equivocada", no "tengo dudas". El prompt también prohíbe explícitamente inventar una cifra técnica (rendimiento, carga, tiempo de secado, medida) de memoria — sale de `web_search`, del catálogo, o se admite que no se sabe.

`web_search_schema` va **primero** en `TOOLS`. `chat()` le pone `cache_control` a `tools[-1]`, y ese debe ser el custom tool; `test_orden_de_tools` truena si alguien reordena la lista. El `type` va atado al modelo (`agent._WEB_TOOL_TYPES`): `web_search_20250305` con Haiku 4.5, Haiku 5.5 y Sonnet 5 (comparten historial); `web_search_20260209` es el default de `tools_for` para cualquier otro modelo.

Dos detalles del server tool que el loop ya contempla: sus bloques nunca son `tool_use`, así que el filtro por `block.type == "tool_use"` los ignora solo; y `stop_reason` puede venir como `"pause_turn"` — el servidor pausa el turno al llegar a su límite interno de iteraciones y se retoma reenviando los mensajes tal cual, sin agregar turno de usuario.

## `web_fetch` — server tool, hermano de `web_search`

Mismo trato que `web_search` (se declara y ya, lo corre Anthropic, sus bloques nunca son `tool_use`) pero para el caso contrario: cuando ya se sabe la URL exacta en vez de tener que buscarla. Cubre el instructivo/ficha técnica: si `search_catalog`/`show_product_card` ya trajeron un `manual_url` para el producto (ver sección de arriba), el modelo llama `web_fetch` con esa URL directo — no gasta una llamada de `web_search` en algo que el catálogo ya le dio resuelto.

Cuando `manual_url` viene vacío (Comex, Urrea, cualquier marca sin patrón en `BRAND_URL_TEMPLATES`), no hace falta una regla aparte que diga "entonces usa `web_search`" — el párrafo de `web_search` en `SYSTEM_GENERIC` ya cubre ese caso desde antes, sin condición ninguna. `web_fetch` no lo reemplaza, solo se salta el paso de búsqueda cuando ya no hace falta.

`web_fetch_schema` va justo después de `web_search_schema` en `TOOLS` — el orden entre los dos no importa, solo que `search_catalog_schema` se quede al final (ver nota de `cache_control` arriba). Mismo versionado atado al modelo: `web_fetch_20250910` con Haiku 4.5, Haiku 5.5 y Sonnet 5.

## `calculate` — tool local

Ataca un problema distinto al de `<grounding>`: aunque el número de entrada sea real (viene de `search_catalog` o de un `web_search` citado), la aritmética sobre ese número la seguía haciendo el modelo "de cabeza" — dividir m² entre rendimiento, multiplicar por manos, convertir litros a galones — y ahí también se cuelan errores. `calculate` no arregla que la fuente esté mal; arregla que la cuenta sobre una fuente buena esté mal.

Evalúa la expresión con `ast.parse(mode="eval")` y una recursión a mano sobre tres tipos de nodo (`Constant`, `BinOp`, `UnaryOp`) — **no** `eval()`. Cualquier otro nodo (`Name`, `Call`, `Attribute`, ...) revienta con `ValueError` antes de tocar nada, así que no hay superficie de código arbitrario ni aunque el string llegue manipulado (p. ej. por una página que `web_search` trajo con un intento de inyección). `test_calculate` en `tests.py` prueba tanto la aritmética como que rechace `__import__(...)`, `open(...)`, nombres sueltos y listas.

Va en `TOOLS` entre `show_product_card_schema` y `search_catalog_schema` — el orden no importa para la lógica, solo que `search_catalog_schema` se quede al final (ver nota de `cache_control` arriba). El ejemplo en `<grounding>` de `SYSTEM_GENERIC` ya modela el flujo completo: `search_catalog` → `web_search` (producto específico) → `calculate` sobre el número citado → respuesta citando la fuente.

## El loop — `run_conversation` y `responder`

Cierra el ciclo: ejecuta los tools que Claude pide y vuelve a llamar a la API hasta que hay respuesta final. Dos versiones de la misma lógica, a propósito — la de web app se copia a un módulo del backend y no debe arrastrar el REPL.

- **`run_conversation(messages, max_turns=10)`** — versión notebook. Muta `messages` (historial en vivo) y regresa el texto final. `repl()` la envuelve con `input()` para probar en Jupyter.
- **`responder_stream(historial, texto_usuario, store, log_event=None)`** — versión web app, en `agent.py` (M2: `store` trae catálogo/mapa/nombre; `log_event` es el callback opcional que `server.py` cablea para poblar `events`). Generador: durante cada turno hace `yield` de un string de status ("Buscando en catálogo…", etc.) apenas el modelo *empieza* a llamar un tool, y termina con un solo `yield` de dict `{messages, cards, suggestions, historial}` en JSON puro (`model_dump(mode="json", exclude_none=True)` — el `exclude_none` importa: sin él, `get_final_message()` deja un campo `parsed_output: null` en cada bloque que la API rechaza al reenviarlo en el próximo turno). `chat_endpoint` envuelve esto en `StreamingResponse` (SSE) para que el frontend actualice el mensaje de "escribiendo…" en vivo. Usa `client.messages.stream()` en vez de `.create()` — es la única diferencia real contra `run_conversation`: mismo `stop_reason`, mismo despacho de tools, mismo orden, solo que streameado para saber que un tool "está corriendo" mientras corre y no después de que ya contestó. Es transporte, no cerebro — no hace falta reflejarlo en el notebook, que no tiene UI a la que darle progreso.

Sigue llamando tools mientras `stop_reason == "tool_use"`, y solo entonces: encadena `web_search` → `search_catalog` → `search_catalog` sin límite fijo. `max_turns` cuenta idas y vueltas, no tools. Los `tool_use` paralelos de un mismo mensaje se responden con todos los `tool_result` en **un solo** mensaje de usuario — partirlos le enseña al modelo a dejar de llamar en paralelo.

El corte es `!= "tool_use"`, no `== "end_turn"`, para que `max_tokens` o `refusal` no cuelguen el loop hasta agotar `max_turns`. Un tool que truena regresa `is_error: true` a Claude en vez de levantar la excepción: puede reintentar con otra query en vez de tronarle la conversación al cliente.

Nota: al retomar un `pause_turn` quedan dos mensajes `assistant` seguidos en el historial. Es válido — la API combina turnos consecutivos del mismo rol (verificado con `count_tokens`).

## `tests.py`

Todos los checks, fuera del notebook para no estorbar. `python tests.py` desde `hardware/`. No gasta un token: el catálogo se prueba contra el CSV real y el loop contra un `chat` falso, así que corre sin llave y sin internet.

El notebook no es importable, así que `cargar_notebook()` ejecuta sus celdas de código en un namespace y los checks verifican sobre eso. Efecto secundario útil: si una celda truena, los checks truenan.

Cubre el catálogo (`load_catalog`, scoring de `search_catalog`, orden de `TOOLS`) y las cuatro salidas del loop: despacho normal de tool, retomar `pause_turn` sin meter turno de usuario, cortar en un `stop_reason` que no es `end_turn`, y devolverle el error del tool a Claude como `is_error`.

## Saludo inicial (prefill)

`agent.make_greeting(store)` arma el texto con el que arranca cada sesión — no se genera con
una llamada a Claude, `server.py` lo mete directo como turno `assistant` al principio del
`historial` (`_historial_inicial`) la primera vez que se ve un `session_id` nuevo. Eso es un
prefill: Claude ve ese turno como si ya lo hubiera dicho.

`dashboard/public/chat.html` no pinta ese texto: muestra su propia bienvenida (Polito, abajo).
Decisión del usuario (2026-10-08): el saludo del backend y el system prompt se quedan con "el
asistente de {tienda}"; Polito es solo de la interfaz.

### Polito (handoff 7, 2026-10-08)

El personaje del chat: un casco con ojos dentro de un círculo. Solo vive en `chat.html`
(`politoColors`/`politoSVG`, copiados del `polito.js` del handoff): header (40 px, "Polito" +
"Asistente de {tienda}"), tarjeta de bienvenida (48 px), banner de campaña sin imagen (88 px),
etiqueta de cada turno e indicador de escritura (24 px), `<title>` y favicon.

**Tarjeta de tienda (handoff 8c, 2026-10-10).** La bienvenida (`renderWelcome`) es una tarjeta gris
con el logo del tenant (sin logo: el nombre de la tienda en texto), el slogan entre comillas
tipográficas (las agrega el front si el texto no las trae; sin slogan no hay línea) y Polito con
"¡Hola! Soy Polito" (fijo) + `welcome_subtitle` de la tienda o, vacío, "Te ayudo a resolver tu
proyecto y encontrar qué comprar." (el mismo en sucursal y en línea). El texto de bienvenida
(`welcome_subtitle`, por tienda) y el nombre los editan admin y superadmin en Marca → «Cómo te presentas»
(rediseño 2026-10, ver "Diseño visual"): una opción por sucursal (`PUT /api/stores/{id}/profile`) y una
por el chat en línea (`PUT /api/online/settings`). Decisión del usuario: antes era solo del superadmin.
Colores, logo y slogan se editan solo en Marca y son los mismos para sucursales y en línea (decisión del
usuario: nada de eso en «Tiendas y en línea»). Si el formulario no manda
el campo (Cotizaciones), no se toca; vacío lo borra. Tiene que ser solo la ayuda: si empieza con
"Hola, soy Polito" se repite con el saludo fijo. El campo del slogan en Marca va sin texto de
ejemplo (decisión del usuario: se confundía con un slogan ya guardado). Abajo, los mismos atajos.
Desaparece con el primer mensaje; en la conversación no salen logo ni slogan. El slogan es por
tenant como el logo (`tenants.brand_slogan`, migración 028, máximo 80, recomendado 60): lo editan
admin y superadmin en Marca → «Logo y slogan» (`PUT /api/branding`) y llega como `slogan` en
`/public/config`. La tarjeta usa solo neutros. Pendiente a propósito (decisión del usuario): la caja
blanca para logos con fondo blanco (`logoNeedsPlate` del handoff), solo si un logo real se ve mal.
`test_slogan`, `test_texto_de_bienvenida` y `test_texto_de_bienvenida_en_linea` lo fijan. **Colores por tenant, sin campos nuevos** (decisión del usuario): casco = acento, círculo =
fondo de la barra; la cresta, el ala, los ojos y las pupilas se calculan por contraste (cresta
blanca en header oscuro, casi negra en claro). `politoColors` acepta `secondary`/`ink` opcionales
que `/public/config` no manda; agregarlos sería una columna en `tenants`. Se arma una vez en
`applyBrand()`. El acento de una campaña también pinta el casco. Los estados del backend
("Buscando en catálogo…") se muestran como "Polito está buscando en catálogo…" (`politoStatus`,
solo si empiezan con gerundio); el backend no cambió. Sin `aria-label` en el mensaje (en un div
sin rol puede tapar el texto): el SVG es `aria-hidden` y "Polito" se lee una vez por turno.

### Idioma de chat.html (2026-11-02)

La interfaz sale en el idioma de la tienda (`stores.language`, el mismo del asistente): `/public/config` manda `lang` (`agent._idioma`: `es` si dice "Spanish", si no `en`). En sucursales y en línea. En `chat.html`, `EN` es un diccionario **con el texto en español como clave** y `t("texto", {vars})` busca ahí: en español regresa exactamente lo de siempre (comparado paso por paso contra la versión anterior, mismo texto). El HTML fijo no tiene marcas: `translateStatic()` recorre los textos, `placeholder` y `aria-label` una vez al llegar la configuración. Un texto nuevo en `chat.html` = `t("...")` + su línea en `EN`; `test_chat_html_traducido` truena si falta (también con los estados de `agent.STATUS_LABELS`). **Sin traducir a propósito:** lo que escribe la tienda (nombre, slogan, bienvenida, campañas, nombres de sucursales y productos), lo que escribe el modelo, las claves de uso de CFDI (su texto es el valor que se manda) y el mensaje de error del chat cuando la configuración no carga (todavía no se sabe el idioma). El botón «Calcular este» manda "Calcular: <nombre>" en los dos idiomas (`agent.PREFIJO_CALCULAR`). **Techos:** los errores que manda el backend (cupón, orden) vienen en español: en inglés se muestra uno genérico (`detalle()`), sin la razón. La hoja de dirección sigue siendo de México (colonia, CP de 5, teléfono de 10) aunque las etiquetas digan Neighborhood/ZIP code.

## Preguntas simples, lo complejo al vendedor

El asistente **no es un vendedor**: contesta preguntas simples y repetitivas para liberar el
tiempo de los vendedores humanos. Se probó (2026-09) un agente que diagnosticaba el problema y
armaba el trabajo completo (`<discovery>`, `<completing_the_job>`, `mostrar_pasos`, botón
"Agregar todo") — tomaba demasiadas reglas y no estaba claro que valiera la pena. Esa versión
vive completa en la branch `archive/agente-vendedor`; no reintroducir piezas sueltas de ella
sin decidirlo.

`<simple_or_complex>` en `SYSTEM_GENERIC` es la regla que decide:

- **Simple (lo contesta):** el cliente nombra un producto o tipo de producto ("pegamento para
  madera", "pilas AA"), o pregunta algo concreto sobre uno (precio, dónde está, cuánto
  comprar). Solo pregunta si la respuesta cambia QUÉ producto o CUÁNTO comprar, y una pregunta
  por mensaje (juntó "¿m²? ¿interior o exterior?" en uno y los chips solo contestaban una).
  Sin límite fijo de preguntas: un límite de dos dejó fuera el color de la pintura, que sí
  cambia el SKU (blanca vs. base pastel/tint/deep). Tres pasos: (1) antes de buscar, **máximo
  una pregunta y solo sobre el uso** del cliente (para qué, dónde va, interior/exterior) — su
  respuesta da las palabras para buscar; **nunca opciones de producto** (tipos, materiales,
  colores, medidas) antes de llamar `search_catalog`, porque todavía no se sabe qué tiene la
  tienda; se salta si la petición ya dice para qué es; (2) buscar; (3) afinar SOLO con los
  resultados: primero tipo, material o uso, y la medida o presentación solo cuando el tipo ya
  está decidido; se consideran todos los grupos de resultados que podrían servir, no solo los
  que mejor coinciden por nombre; cada respuesta posible debe dejar un grupo concreto, y si los
  resultados no difieren en algo, no se pregunta. Los tipos se nombran solo si están en los
  resultados y se describen solo con palabras de sus nombres. **Se pregunta por todos los tipos
  encontrados (hasta 4), con un chip por tipo**; con más de 4, los 4 con más productos y "otro"
  cubre el resto. En los tres
  pasos, siempre sobre el producto, nunca sobre la situación del cliente (eso es diagnosticar
  → vendedor). Los m² van al final (cambian cuánto, no cuál). Diferencias de gusto (acabado)
  no se preguntan: una card por opción.
  **Producto genérico vs. tipo concreto** (decidido 2026-09-27). Si el cliente nombra algo
  genérico ("aislante", "pegamento"), se busca y se pregunta por los tipos que salieron (placa,
  colchoneta, tubo...). Si nombra un tipo concreto ("placa aislante"), ya escogió el tipo: se
  pregunta por las variantes de ESE producto (baja/alta densidad) y después la medida — no se le
  ofrecen otros productos que no pidió (tubo, colchoneta). Si lo que pidió es tan específico
  que sus resultados no tienen `diferencias` de tipo, se pregunta directo la medida o se
  muestra la card. Antes "placa aislante" se trataba como genérico y se le ofrecían tubo y
  colchoneta; se cambió porque una placa no es un rollo ni un aislante para tubo.
  Historia de por qué las opciones salen siempre de la búsqueda: (a) buscaba directo y
  preguntaba el grosor sin preguntar nada del tipo; (b) se cambió a preguntar antes de buscar,
  y en producción la pregunta salió de memoria ("¿para tuberías, muros o techo?") y la segunda
  también ("¿placa rígida de poliestireno o rollo de fibra de vidrio?"), con materiales que el
  catálogo no dice. De ahí: las opciones de producto siempre después de `search_catalog`.
- **Complejo (al vendedor, sin preguntar nada):** el cliente describe un problema o síntoma en
  vez de un producto ("tengo humedad", "gotea la llave"), o el trabajo necesita varios
  productos distintos. Se decide por lo que dice el cliente, no por contar preguntas. Respuesta: que hable con un vendedor en el mostrador, y que si ya
  sabe qué producto busca, le dice dónde está. Sin chips, sin productos, sin adivinar la causa.
  Una foto de un daño cuenta como complejo (`<photos>`).
- **Trabajo (motivo `trabajo`, 2026-10-07, decisión del usuario):** el cliente dice un trabajo que quiere
  hacer en un lugar ("quiero pintar mi sala") en vez de pedir un producto, aunque el trabajo nombre uno
  (pintura): lleva varios productos y a veces trabajo en mostrador (mezclar la pintura). Mismo camino que
  un problema: con guías, primero `consultar_fichas` (`mandar_a_vendedor(trabajo)` sin consultarlas se
  rechaza, igual que `diagnostico`); sin guías, vendedor directo. Texto propio en `VENDEDOR["trabajo"]`
  (el de `diagnostico` dice "encontrar la causa"). "¿Tienen pintura?" y "busco pintura para mi sala" siguen
  siendo producto. En vivo con Haiku 5.5: pintar mi sala 5/5 al vendedor; los dos controles 6/6 buscaron.
  Ejemplos con marcadores en `<simple_or_complex>`. `test_diagnostico_revisa_fichas_primero` lo fija.

**Cómo se mide:** cada derivación termina con `<handoff/>`. `responder_stream` la quita (el
cliente nunca la ve; `agent.HANDOFF_RE`), borra los chips de ese turno y registra un evento
`handoff` con el mensaje del cliente. La analítica (`analytics_routes.py`, **todos los planes**)
muestra "Resueltas vs. al vendedor" (sesiones con `handoff` / sesiones con `user_message`) y
"Qué se manda al vendedor" (esos mensajes). Un producto que no está en el catálogo NO es
derivación — eso ya lo cuenta "Sin resultado".

**Trabajo manual en tienda** (mezclar/tintar pintura, cortar cable/tubo/vidrio/madera, copiar
llaves): el bot pregunta si lo necesita en cuanto aparece la necesidad (pintura de color:
"¿Necesitas que te la mezclemos o solo quieres llevarte la base?" — excepción al límite de dos
preguntas antes de buscar). Si no (solo la base, el rollo completo), busca y card normal sin
handoff. Si sí, handoff puro: "pasa al mostrador" + `<handoff/>`, **sin card y sin calcular
cantidad** — el mostrador resuelve las dos cosas. Antes mostraba la card del producto y salió
en producción que eso empujaba al modelo a presentar una pintura que no es base como "lista
para tintar" (la 1801 VINIYL ACRYL; era el ejemplo "bad" de `<grounding>`, quitado el
2026-09-26 porque la tienda piloto vende Multitono y el ejemplo se podía copiar).

**Nombres del POS ≠ palabras del cliente.** "4702 GALON MULTITONO BASE TINT" no dice "pintura"
ni "interior", así que `search_catalog("pintura interior color")` nunca la trae. `<tools>` le
pide al modelo que, en cuanto un resultado sirve, busque de nuevo por la palabra de la línea
(`multitono`) para ver todas sus versiones y presentaciones.

Cantidades (`<quantities>`): en cuanto el cliente da la medida ("son 20 m²") — no hace falta
que pregunte "¿cuánto?". Si la cantidad depende de cuánto rinde el producto (pintura,
impermeabilizante, pasta), el rendimiento sale SOLO de la ficha técnica de la marca leída en
esa conversación (`web_fetch` al `manual_url`, si no `web_search`), sin pedir permiso para
buscar; si sale del nombre ("ROLLO 100 M"), no se busca nada. Nunca de memoria ni como "estimación general" —
salió en producción (Haiku dijo "rinde 10 m² por mano" sin buscar y luego ofreció un chip de
estimación). Si la marca no publica el dato: sin número, al vendedor con `<handoff/>`.
Dato técnico vs. opción del cliente: el rendimiento y el tamaño de cada presentación son dato
técnico (ficha o nombre; el galón NO es 3.785 L por default — el de pintura en México suele ser
4 L, sale del nombre o la ficha); la medida y lo que el cliente elija son del cliente. Reglas generales, sin
fórmula fija: cada dato técnico se usa tal como lo dice la fuente, con lo que ya incluye (un
rendimiento "a 2 manos" ya trae las manos — salió en producción: el bot multiplicó otra vez por
2 porque el prompt traía la forma "<m²> × <manos> ÷ <rendimiento>"); un rango nunca se promedia,
se usa el extremo que pide más producto (el rendimiento más bajo). Presentaciones: se calcula
cuántas unidades y el total de CADA presentación y se sugiere la más barata — varias chicas
suelen salir más baratas que una grande (salió en producción: 30 m² → cubeta de $2,388 cuando
dos galones costaban $1,105, porque la regla decía "la presentación que cubra la cantidad", en
singular). Si el nombre no dice cuánto trae ("GALON" sin litros), sale de la misma ficha. Con la medida en mano se calcula sin preguntar
"¿quieres que te calcule?" y se enseñan los números usados y su fuente.
**Candado de `calculate`** (`agent._run_tools` y su espejo en `run_conversation`): una
`show_product_card` con `cantidad_sugerida` regresa `is_error` si en una vuelta anterior del
turno no hubo `calculate` — el log de producción mostró que Haiku nunca la llamaba (3 llamadas:
buscar → card → texto) y hacía la cuenta de memoria. El modelo ve el error, calcula y reintenta.
Es por turno, no por conversación. `test_cantidad_sin_calculate_se_rechaza` lo fija.
La medida se pide con pregunta abierta y SIN chips: un chip "Entre 10 y 50 m²" no se puede
calcular y obligaba a volver a preguntar (salió en producción).

**Siempre card, nunca "¿te la muestro?"**: un producto confirmado en el catálogo se muestra con
`show_product_card`, nunca descrito en texto ni ofrecido con permiso. En comparaciones, una
card por opción. Tampoco se nombra un producto sin su card en la misma respuesta — si todavía
se está preguntando, no se nombra (salió en producción: "Tengo la Multitono Max… ¿cuántos m²?").

Los chips no los escribe el modelo cuando hay cards: `<suggested_replies>` le pide no
escribir `<suggested_n>` en ese caso, y `responder_stream` los pisa con `CHIPS_CON_TARJETAS`
(genéricos, en español o inglés según `store.language`) si de todos modos llegan — regla de
prompt + código que no confía en que la siga. Los chips del modelo solo aparecen cuando hace
una pregunta aclaratoria. La pregunta ofrece hasta cuatro opciones y los chips las repiten con
las mismas palabras y en el mismo orden, **un chip por opción**, más uno final fijo "No estoy seguro
/ otro" (salió en producción: "¿manual o eléctrico?" con chips "Manual · Inalámbrico o de impacto
· No estoy seguro"). Antes eran máximo dos opciones y 3 chips; con "pegamento" (4 tipos reales)
el modelo juntó dos en un chip ("Para tuberías o cerámicas") y dejó "de contacto" sin chip —
por eso `agent.MAX_CHIPS = 5` (hasta 4 tipos + "No estoy seguro / otro"). Si el cliente toca
ese último, no se vuelve a preguntar: una card por opción. Medidas (m², metros) siguen sin chips.
Muchas variantes del mismo producto (colores, más de 4): pregunta abierta ("¿De qué color la
buscas?") y sin chips — no caben todas y un chip "otro" no ayuda. Distinto de los TIPOS de
producto, donde con más de 4 se nombran los 4 con más productos.

**Candados de las preguntas** (`responder_stream`, 2026-09-26). El prompt ya pedía chips =
opciones de la pregunta y describir tipos solo con palabras de los nombres; Haiku no lo cumplía
("Tenemos placa aislante de poliestireno", chips "De 1" o 2"", "colchonetas aislantes para
tubos"). Dos revisiones en código, solo cuando la respuesta es una pregunta (chips del modelo,
sin cards, sin handoff):

1. **Chips = pregunta** (`agent._chips_descuadrados`): cada chip cabe en UN pedazo del mensaje
   (partido por puntuación y " o ", no por " y ": "para pisos y cerámica" es una opción), y si la
   pregunta trae lista ("¿Cuál buscas: A, B o C?") cada opción tiene chip.
2. **"Tenemos…" = catálogo** (`agent._frases_inventadas`, solo si hubo `search_catalog` en el
   turno): por frase (partido también por " y ", paréntesis, guiones), las palabras de producto
   — las que salen en algún nombre del catálogo de la tienda — tienen que ir juntas en el nombre
   de UN producto de lo que regresó la búsqueda (`_ranked` de cada query del turno, no solo lo
   mostrado). Comparación por prefijo porque los POS abrevian ("ALTA DENSID"). `_NO_NOMBRAN`:
   palabras de conversación/medida que sí salen en nombres ("tres", "espesor", "usos") — un falso
   rechazo nuevo = una palabra ahí.

Si falla: el modelo recibe un aviso (`AVISO_CANDADOS`) con qué falló y reescribe UNA vez; el
intento rechazado y el aviso no quedan en el historial; si vuelve a fallar se manda igual. Cada
rechazo es un evento `candado_chips` / `candado_tenemos` (query = mensaje del cliente → falla).
En preguntas en español el último chip siempre es `CHIP_OTRO` ("No estoy seguro / otro").
Prueba en vivo con el catálogo piloto (25 turnos): chips descuadrados 10 → 3, "tenemos"
inventado 12 → 3, pero hubo reintento en 19 de 25 turnos (una llamada más, ~2-4 s).
Techos: una palabra inventada que no está en ningún nombre del catálogo se cuela; el texto de
respuestas con cards no se revisa; que pregunte medida antes que tipo no lo cubre ninguno.

**Candado de tarjetas: ¿es lo que pidió?** (`agent._aviso_de_tarjeta` + `revisar_tarjeta`, en el
`show_product_card` de `tool_funcs`; espejo en `run_conversation`, 2026-10-07). Salió de la prueba A/B con
Haiku 5.5: "busco placa aislante" → «Cinta aislante negra» (comparte la palabra común, es otro producto). Dos
pasos: (1) **filtro gratis de palabras**: la tarjeta es sospechosa si no trae alguna palabra del mensaje de
este turno que el modelo también usó en sus búsquedas (sin `_CONECTORES` ni medidas); (2) **las sospechosas
las decide `revisar_tarjeta`**, una llamada corta a `agent.model` sin pensar (`REVISOR_TARJETAS`, "SI"/"NO",
~$0.0001). Si dice que es otro producto, error con aviso **una vez por sku**: si el modelo la vuelve a mandar
(sustituto, dicho en el `texto`), pasa. Si la API del revisor falla, la tarjeta pasa: un error técnico nunca
termina en "no lo tenemos". Las tarjetas no se repiten cuando el modelo reenvía todas. Sin búsqueda en el turno
o con «Calcular este», no se revisa. Por qué el revisor: solo con palabras, el candado avisaba de más con
lugar o uso (azotea, sala) y verbos (pintar): avisó en 10 de 10 corridas de "tornillos para madera" (Pijas) y
en una corrida el modelo se rindió con "no lo tenemos" teniendo el impermeabilizante. Eval del revisor fuera del
chat (33 casos x3, 11 nunca vistos al escribir el prompt): 32/33 estables; techo: un sustituto muy cercano que
el cliente no nombró (clavos → «Tornillos para madera») lo da por bueno. En vivo después (12 corridas: placa,
azotea, tornillos, pintura para mi sala): 0 avisos de más, mismas respuestas correctas. `test_aviso_de_tarjeta`
lo fija. En el mismo cambio, `<tools>` dice que un resultado que solo comparte la palabra común es otro producto
(ejemplo malo con marcadores) y que un sustituto lo dice en su `texto`.

**Candado de `fuera_de_tema`** (`responder`, junto al de `saludo`; espejo en el notebook): después de un
`search_catalog` en el turno se rechaza ("lo buscaste: es un producto; si no lo hay, `no_lo_tenemos`").
En la prueba A/B, "¿tienen veneno para ratas?" (4.5) y "¿tienen ácido muriático?" (5.5) buscaron y
contestaron "solo te ayudo con productos de la tienda". `<flow>` y `<scope_and_safety>` ahora dicen que
químicos, venenos, solventes y ácidos son productos de ferretería. En vivo: 5/5 y 5/5 "no lo tenemos". No
se espeja en `main.ipynb` (chips y `<msg_n>` son camino web).

**Dos familias de tags, mismo mecanismo, un solo parser.** `<msg_1>`, `<msg_2>`... son las
burbujas del propio agente (una idea por tag, ver `<multi_message>`); `<suggested_1..5>` son
los chips en voz del CLIENTE (primera persona, como si él los fuera a mandar) — el canal por el
que pide un complemento que el agente solo nombró por tipo. `agent._extraer_tags()` es el regex
compartido entre ambas familias (mismo contrato: un tag abierto sin cerrar por `max_tokens`
se tira, no se le muestra crudo al cliente); `agent.split_reply()` lo usa dos veces y regresa
`(mensajes, chips)`. Si el modelo no usó `<msg_n>` (no debería, pero por si acaso), el texto
completo se manda como un solo mensaje en vez de perderse.

El payload que sale por SSE es `{messages: [...], cards: [...], suggestions: [...]}`
— `messages` es una LISTA, no un string; `server.py` la reenvía tal cual y `chat.html` pinta cada
elemento como su propia burbuja (`addMessage` una vez por mensaje), luego las cards, luego los
chips (`renderSuggestions`, que se limpian al abrir cada turno nuevo). El
`historial` que se le manda de vuelta al modelo sí guarda los tags crudos — no se limpia, le
enseña al modelo su propio patrón turno a turno.

`split_reply`/`_extraer_tags` son camino web (como `log_event`), no cerebro — no se espejan en
`main.ipynb`. Los bloques de prompt (`<simple_or_complex>`, `<quantities>`,
`<multi_message>`, `<suggested_replies>`) sí son cerebro y van en `SYSTEM_GENERIC` Y en la
celda 2 de `main.ipynb`, como cualquier otro cambio a ese prompt.

## Ejemplos en el system prompt: siempre con XML

Todo ejemplo dentro de `SYSTEM_GENERIC` va en su propio tag `<example type="bad">...</example>` /
`<example type="good">...</example>` (o `<example>` si no es comparación) — nunca como
"e.g. ...", "Example: ..." o una frase de ejemplo metida a media regla. La regla dice qué
hacer; el ejemplo va aparte, en XML, justo debajo de la regla que ilustra.

**Sin números concretos en ejemplos de cantidades/datos técnicos** — usar marcadores
(`<m²>`, `<rendimiento>`). Salió en producción: el prompt traía "20 m² × 2 manos ÷ 10 m²/L =
4 L → 1 galón", el cliente dijo "unos 20 metros" y el bot contestó exactamente 4 L y un galón,
sin buscar ni calcular. Un número en un ejemplo pesa más que la regla que dice "no de memoria".

**Ejemplos `bad` con marcadores, nunca con productos reales** (`<tipo A>`, `<uso A>`,
`<material>`). Salió en producción (2026-09-26): "placa aislante" → el bot contestó "placas
rígidas de poliestireno y rollos de fibra de vidrio" con chips "Placa rígida · Rollo" — copia
casi literal de dos ejemplos `bad` del paso 3, con tipos que los nombres del catálogo no dicen.
La etiqueta `type="bad"` no protege: si el cliente escribe las mismas palabras que un ejemplo,
Haiku copia el ejemplo. `SYSTEM_GENERIC` abre con un aviso de que los ejemplos son forma, no
contenido, pero el aviso solo no alcanza — lo que lo arregla es que el ejemplo malo no traiga
nada concreto que copiar.

## `agent.py` es una copia de `main.ipynb`, no un import

**Desde M2 el cerebro vive en `hardware/agent.py`, no en `server.py`.** `server.py` quedó
solo con transporte: FastAPI, SSE, sesiones en memoria, resolución de tienda por token,
y las rutas de `/api/*`. El espejo con el notebook ahora es **`main.ipynb` ↔ `agent.py`**.

No hay mecanismo compartido: `agent.py` repite a mano el "cerebro" que se prototipa en
`main.ipynb` — `SYSTEM_GENERIC`, `build_system_store` (era `SYSTEM_STORE`), `make_greeting`
(era `GREETING`), `TOOLS`/schemas, `HEADER_ALIASES`, `load_catalog`, `search_catalog`,
`show_product_card`, `calculate`,
`guardar_ficha` (+ `_es_dominio_de_marca`), y el loop (`run_conversation` en el notebook ↔
`responder_stream` en `agent.py`). Es a propósito (ver "El loop": la web app no debe
arrastrar el REPL), pero implica que **cualquier cambio a la lógica del agente hecho en
uno de los dos archivos se replica a mano en el otro** en el mismo cambio — no queda como
pendiente. Aplica a: system prompts, tools y sus schemas, `HEADER_ALIASES`, scoring de
`search_catalog`, el texto del saludo, la forma de `<store_profile>`, y la forma del loop
(qué corta, qué reintenta, orden de tools).

**No aplica** a lo que M2 sí cambió y el notebook no necesita seguir:
- el catálogo, el mapa y el nombre entran como `store` (un `agent.Store`) por request en
  vez de ser globals — el notebook sigue siendo single-store, con `CATALOG`/`store_map`
  globales. Es el refactor multi-tenant que la sección "Prompt caching multi-tenant" ya
  daba por diferido en el notebook.
- `async`/locks/errores HTTP tipados (MC) y los callbacks `log_event` (`events`),
  `persist_image` (imagen por búsqueda perezosa) y `persist_fact` (fichas de producto,
  `product_facts`) — plomería de servidor, no cerebro. El notebook valida igual (mismas
  reglas, mismo `ValueError`), solo no persiste nada — `show_product_card` y
  `guardar_ficha` del notebook son síncronos y sin DB.
- FastAPI/Pydantic (`ChatRequest`, `chat_endpoint`) y el manejo de sesión en `server.py`.

Antes de dar por cerrado un cambio a lo de arriba, correr `python tests.py` — `cargar_notebook()`
verifica el notebook y hay checks aparte sobre `agent.py`, así que un desfase real debería tronar ahí.

## Prompt caching multi-tenant

Dudas frecuentes al pensar en más de una tienda bajo un solo backend (hoy solo hay una, ver `store_name` arriba):

**¿Se pueden tener varios caches, uno por tienda?** Sí, automático, sin configurar nada. El cache no tiene noción de "tenant" — la clave es el hash de los bytes exactos del prefijo (`tools` → `system` → `messages`) en cada request. Cada `system` distinto genera su propio linaje de cache, independiente de los demás.

**¿Cómo se le dice idioma/nombre de tienda sin romper el cache?** `SYSTEM_GENERIC` + `SYSTEM_STORE` (arriba) ya están separados para esto: el genérico es idéntico para toda tienda futura, el de perfil es chico y propio de cada una. El día que haya tienda #2 bajo un backend multi-tenant real, su primer request solo paga cache-write del `SYSTEM_STORE` (chico) — el `SYSTEM_GENERIC` ya lo escribió la tienda #1 y se lee. Esto asume que `store_name`/`store_map`/etc. se resuelven una sola vez por tienda (hoy: al importar el módulo) y no se recalculan en cada request — si en algún momento se vuelven dinámicos por request, hay que seguir garantizando bytes idénticos entre requests de la misma tienda, o cada llamada paga escritura y nunca lee.

**Tercer bloque opcional: `<special_client_request>`** (`agent.build_special_request`, espejo `SYSTEM_SPECIAL_REQUEST` en `main.ipynb`). Instrucciones propias de una tienda (columna `stores.special_request`, solo las edita el superadmin en `/superadmin/[tid]/tiendas` → pestaña de la sucursal → «Instrucciones especiales», vía `PUT /api/admin/stores/{sid}/assistant`). Va AL FINAL del `system`, con su propio `cache_control`, y solo si hay texto. Gana sobre las reglas generales cuando chocan, excepto `<grounding>` y `<scope_and_safety>`. El texto de bienvenida del chat (`welcome_subtitle`) ya no está ahí: desde 2026-10-10 lo editan admin y superadmin en «Perfil de la tienda» (ver "Tarjeta de tienda"). Máximo de breakpoints de caché: 4. `agent.py` usa 3; el notebook usa 4 (su `chat()` le pone uno al último tool), así que no cabe un bloque más sin quitar otro.

**¿Alcanza hoy para que el caching haga algo?** Sí (ver "Tecnología / arquitectura" arriba) — `system + tools` ya pasó el piso de 4096 tokens de Haiku 4.5 según creció `SYSTEM_GENERIC`. Con Sonnet 5 (1024) y Haiku 5.5 (512) el piso es aún más bajo, así que cachea en cualquiera de los modelos.

**Multi-tenant real (store_id, un solo backend, N tiendas)** es más que caching — implica servir catálogo/system distintos por request, no solo partir el `system`. Ese refactor (pasar `system`/`TOOLS`/`catalog` como argumento en vez de global, ver comentario al final de la celda del loop web en `main.ipynb`) queda para cuando exista una tienda #2 real: hoy no hay un segundo catálogo contra el cual validar la forma (¿store_id por path? ¿header?), y `server.py` no tiene tests que lo cubran. Cuando llegue, un solo backend en un solo Railway (no uno por tienda) es la opción simple de operar.


## Tecnología Web

Todo lo que se construya de dashboard/web app para clientes y superadmin (distinto del prototipo notebook/`server.py`, que es el cerebro del agente) tiene que estar pensado para ser deployed con Vercel/Railway/Auth0:

- **Frontend** (dashboard, panel de admin/superadmin) → Vercel.
- **Backend** (API, lo que hoy vive en `server.py`) → Railway.
- **Auth** → Auth0.

Si el código generado requiere configuración en alguna de estas plataformas, agregar al final de la respuesta los pasos de setup (ej. variables de entorno en Vercel, flujos en Auth0, etc).

Stack tentativo, aún no decidido en definitiva: Next.js (TypeScript) para el frontend, Python/FastAPI para el backend — para poder reciclar directamente la lógica de `server.py` sin reescribirla en otro lenguaje. Actualizar esta línea si cambia.

### Multi-tenant real (dashboard)

La sección "Prompt caching multi-tenant" ya cubre el refactor pendiente en el agente (`store_id`, catálogo/system por request). El dashboard web tiene que construirse *ya* pensando en ese modelo: muchos clientes, cada cliente con varias tiendas, cada tienda con su propio catálogo (CSV, API, u otro medio a futuro). No construir nada que asuma una sola tienda por cliente o un solo catálogo global.

**Zona horaria por tienda** (2026-10-05): `stores.timezone` (IANA, default `America/Mexico_City`, migración 021), editable por admin y superadmin en el perfil de la tienda (selector con zonas de MX y US; el backend acepta cualquier zona IANA válida). `events.ts` y `orders.created_at` se guardan en UTC: la analítica (rango de fechas, horas pico, volumen por día) y el vencimiento de cupones (`coupons_routes.hoy(store.timezone)`) los pasan a la hora de la tienda. Nunca usar `date.today()` ni `extract(... FROM ts)` sin zona en algo que vea el cliente.

### Niveles de configuración: superadmin y admin

- **Superadmin** = altavision (nosotros).
- **Admin** = el cliente (retailer) que administra su propio dashboard.

Antes de construir cualquier configuración nueva, preguntarse a qué nivel pertenece. Si es ambiguo, preguntar para confirmar — si es obvio por el contexto (ej. "editar el catálogo de mi tienda" es claramente admin), no hace falta confirmar cada vez.

### Planes y features

Hay distintos tiers con distintas features habilitadas. Antes de construir una feature nueva del dashboard, preguntar en qué plan(es) debe estar disponible — no asumir que aplica a todos.

### Reciclar antes de crear

Antes de construir algo nuevo para el dashboard, revisar si la lógica ya existe en `server.py` / `main.ipynb` y exponerla vía API en vez de reimplementarla. Si una pieza aún no existe, planearla explícitamente antes de construirla.

### Diseño visual

El diseño (colores, logos, botones, tipografía) del dashboard debe seguir el de altavision-landing (`/home/alex/dev/AV/AV-Landing/av-landing/`) para paleta y tipografía — pero **el nivel de pulido** (spacing, sombras, radios, composición de tarjetas, sidebar con avatar, iconos reales en vez de texto plano) tiene que igualar el de `/home/alex/dev/AV/AV-Platform/frontend/` (`app.altavision.ai`), el dashboard hermano ya en producción: mismo lenguaje visual de `src/components/layout/` (Sidebar, Header, DashboardLayout) y de sus pantallas reales, no solo los valores de color de av-landing. La primera pasada de M10 solo copió valores de av-landing y quedó plana — ver PLAN-DASHBOARD.md M10 "Estado de la implementación" para el redo y por qué. Esto es **solo referencia visual**, no una dependencia de build; ambas rutas son locales a esta máquina y pueden no existir si el repo se mueve o se clona en otra.

#### Cómo copiamos el diseño de AV-Platform (reglas fijas)

Estas reglas salieron de la sesión de rediseño post-M10 y **mandan sobre cualquier otra intuición de diseño**:

1. **AV-Platform es la fuente de verdad, se copia 1:1.** Cuando algo se vea distinto o "no termine de convencer", NO aproximar a ojo: abrir el archivo real en `/home/alex/dev/AV/AV-Platform/frontend/src/` (`components/layout/{Sidebar,SuperAdminSidebar,DashboardLayout,Header}.jsx`, `components/ui/{Card,Button,Badge}.jsx`, `styles/globals.css`, `tailwind.config.js`) y copiar sus clases/valores tal cual, traduciendo solo React-Router → Next y `dark:` → token.

2. **Un solo tema claro** (canvas blanco, navy como primario), sin dark mode ni clase `dark`. `:root` en `app/globals.css` **es** el tema; sus comentarios dicen a qué token del handoff corresponde cada variable.

3. **Barra lateral: la del rediseño 2026-10** (ver la sección de abajo; `components/dashboard-shell.tsx`, `components/nav-link.tsx`).
   - Bloque de marca: el logo nuevo (casco y ojos, 2026-10-07) como `<AvLogo />` de `components/av-logo.tsx` a `fontSize: 22`, estático. Estilos y paleta en `app/av-logo.css`, copia del mismo archivo de av-landing (`src/av-logo.css`, `src/components/AvLogo.jsx`): un cambio va en los dos. El login lo anima (`motion="entry"`, ojos que siguen el cursor) y `app/{admin,superadmin,ordenes,quotes}/loading.tsx` usan `AvLoader`. Los archivos del logo para subir a otros servicios están en `public/brand/` (Auth0: `simbolo-auth0-150.png`, 150×150 transparente, el que conviene para el login; `logo-casco-auth0.png` es el formato ancho 900×180 del logo anterior). **Sin subtítulo** bajo el logo (nada de "Panel de tienda" ni repetir "altavision").

4. **Reutilizar, no reinventar.** (Excepción: las piezas del rediseño 2026-10 en `components/rd.tsx`, ver abajo.) Los componentes (`Card`, `Button`, `Badge`, `Alert`, `Input`, `Table`, …) ya leen las CSS vars — el cambio de tema es cambiar `:root`, no tocar componentes. No crear componentes nuevos ni un tema paralelo. Si falta un componente shadcn, instalarlo con `npx shadcn@latest add <nombre>`, no escribirlo a mano.

5. **Sin hex sueltos para superficies.** Fondo/tarjeta/borde/texto salen de los tokens (`bg-background`, `bg-card`, `border-border`, `text-foreground`, `text-muted-foreground`). Excepción documentada con comentario `ponytail:`: el `bg-white` del QR en `qr-card.tsx` (tiene que escanear).

#### Rediseño 2026-10 (handoff «admin rediseño»)

Handoff de diseño (prototipo HTML, `design_handoff_admin_rediseno`) aplicado **solo en el frontend**: mismas rutas, endpoints, campos y validaciones. Decisiones del usuario: **solo cambian las pantallas que trae el handoff** (barra lateral, Marca, Tiendas y en línea, Pagos y facturas, Analítica, Campañas, Órdenes); Panel, Catálogo, QR y cartel, Cupones, Equipo y Pedidos en línea **se quedan como estaban**. El superadmin también se rediseñó (sus Marca, Analítica y En línea + Tiendas y Pagos por tenant), y el empleado ve el mismo tablero de órdenes.

- **Piezas:** `components/rd.tsx` (`RdPage`, `RdHeader`, `RdSection` = tarjeta de sección numerada, `RdField`, `RdPair`, `RdSwitch`/`RdSwitchRow` en lugar de casillas, `RdSegmented`, `RdStickyBar`, clases `rdInput`/`rdBtn`/…) y `components/rd-back.tsx`. Colores `rd-*` en `tailwind.config.js` y fuentes `font-rd` (Figtree) / `font-rdmono` (JetBrains Mono) en `app/layout.tsx`, **aparte** de los tokens de shadcn para no tocar las pantallas que no se rediseñaron. `rd.tsx` va **sin** `"use client"` a propósito (no usa hooks): desde un archivo cliente, sus clases llegaban a las páginas del servidor como referencia y no como texto (la tabla de Campañas salió sin estilo).
- **Barra lateral:** navy `#141a6b`, 248 px, nav en grupos (Ventas / Productos y promos / Ajustes). Abajo: avatar, nombre elegido (o «Sin nombre»), `correo · Rol` y el botón punteado «+ Agregar mi nombre» que abre el editor en el mismo lugar (`operador-picker.tsx`); con nombres guardados sigue el selector de quién usa la cuenta (decisión del usuario). Menos de 900 px: barra navy arriba con ≡ y el título; el menú es un cajón encima del botón de Ayuda.
- **Dónde quedó cada ajuste:** Marca = colores, logo y slogan (el logo se sube al «Guardar logo y slogan», ya no al elegirlo) y «Cómo te presentas» (nombre y bienvenida por canal) con vista previa en vivo: el iframe del chat es del mismo origen y se le cambian colores y textos sin guardar. **Tiendas y en línea** (misma ruta que la antigua «Configurar en línea», `app/admin/en-linea/configuracion/`): pestaña «Chat en línea» (lo de `PUT /api/online/settings` menos nombre y bienvenida) y una por sucursal (a qué se dedica, zona horaria, mapa de pasillos, «Carrito y pedidos», y para el superadmin las instrucciones especiales). **Pagos y facturas** (`/admin/pagos`, nueva): NetPay, pago con tarjeta por canal, factura. Superadmin: `/superadmin/[tid]/{marca,tiendas,pagos}`; `/superadmin/[tid]/en-linea` quedó solo con activar y el límite.
- **Guardar sin borrar:** `PUT /api/stores/{id}/profile` reemplaza `description` y `store_map` con lo que llegue y `PUT /api/online/settings` guarda todo junto. Por eso Marca manda la descripción y el mapa tal como están (sin zona horaria: el backend no la toca) y, para el en línea, toda su configuración (`onlineFormData`); Tiendas manda los campos ocultos de nombre y bienvenida. Probado en local guardando en una pantalla y revisando la otra en la base. Techo: si dos personas editan el mismo canal en Marca y en Tiendas al mismo tiempo, gana la última que guarde.
- **Analítica:** resumen (5 indicadores), «Para atender esta semana» (hasta 3 avisos con reglas fijas sobre los mismos datos: lo más buscado sin resultado, órdenes creadas − completadas, lo más mostrado y no agregado; sin avisos no sale) y gráficas por pregunta; «Lo que se mandó al vendedor» se conservó aunque el prototipo no lo traía. Lo de Pro/Escala sigue igual («Contactar ventas»).
- **Campañas:** crear es `/admin/en-linea/campanas/nueva`; editar reusa el formulario (la imagen se sube al elegirla, como antes).
- **Órdenes:** columnas Nuevas | En proceso, «Completadas hoy» abajo, filtro de tienda sobre la lista que ya trae el tablero (sin llamada nueva).

### Construcción por módulos

El desarrollo del dashboard avanza módulo por módulo (ej. primero la interfaz para subir CSV, luego cambiar colores, etc). Cada módulo nuevo debe integrarse con lo ya construido — verificar que la app siga funcionando como un todo coherente, no como piezas sueltas.

### Comandos de desarrollo

**Backend (`hardware/`)** — Python 3.12, venv en `../venv`:

```bash
docker compose up -d db                  # Postgres 16 en localhost:5433
../venv/bin/pip install -r requirements.txt
../venv/bin/python db.py                  # aplica schema/*.sql + siembra el superadmin (idempotente)
../venv/bin/python seed_store.py          # tienda de prueba "Ferretería Chiconcuac" desde catalog.csv
../venv/bin/python tests.py               # checks del cerebro + MC + M2 — sin DB, sin llave, sin internet
../venv/bin/python embeddings.py          # M13: completa las fichas (vectores de Voyage y nombres de producto que falten)
../venv/bin/python eval_fichas.py "<tienda>"  # M13: acierto de búsqueda en fichas (DB local + llaves; --nuevo = 41 llamadas a Haiku)
../venv/bin/python auth.py                # self-check offline de la verificación RS256
../venv/bin/python admin_routes.py        # self-check offline de validators y qr_token
../venv/bin/python catalog_routes.py      # self-check offline del parseo/normalización de CSV (M3)
DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --reload   # :8000
```

No hay linter configurado. `python tests.py` es la barrera antes de cerrar cualquier
cambio al cerebro (`agent.py` ↔ `main.ipynb`).

**Frontend (`dashboard/`)** — Next 14 (App Router, TS). Necesita Node 20 para `@auth0/nextjs-auth0` v3:

```bash
cp .env.local.example .env.local          # DEV_AUTH_EMAIL para el stub de Auth0
npm install && npm run dev                # :3000 — /superadmin, /admin
npm run build                             # lo que corre Vercel
```

El chat del cliente final es `dashboard/public/chat.html` (estático). Local:
`http://localhost:3000/<qr_token>` (el rewrite de `next.config.mjs` lo manda a
`chat.html?t=<token>`); el token sale de `seed_store.py` o de la tabla `stores`.

### Privacidad (LFPDPPP)

Dado que se procesan datos de clientes por tienda, nunca guardar o loggear PII sin que exista un Aviso de Privacidad asociado a esa captura de datos. Si una feature nueva del dashboard involucra datos personales, señalarlo explícitamente antes de construir.

**El asistente en línea (M14) sí captura PII**: nombre, teléfono y correo (recoger y envío) y dirección (envío), en `orders.customer` / `orders.shipping`. No pasan por el modelo (van directo de la hoja de datos a `POST /public/orders`), nunca salen por `/public/*`, y `orders` no se borra con `retention.py` (es registro comercial). La hoja enlaza a `stores.privacy_url` del en línea o, vacío, a `/privacidad.html`.

**La factura (2026-10-10) captura PII también en la sucursal:** nombre, teléfono, correo, uso de CFDI y la constancia de situación fiscal completa (RFC, CURP, domicilio fiscal…), en `orders.customer`/`cfdi_use` y `order_invoice_files`. Ver "Factura en el carrito".

**Aviso de privacidad (2026-10-10):** `privacidad.html` es el aviso nuevo del usuario (secciones 1 a 10, copiado tal cual, incluso «notas de entrega», que el formulario no pide; decisión del usuario). **No desplegar hasta llenar los corchetes:** domicilio, correo de privacidad, URL del aviso, fecha, plazo de conservación de pedidos, proveedores de nube y correo, enlace al aviso de NetPay. Su sección 5 afirma que el formulario no llega a Claude: lo fija `test_factura_no_llega_a_claude`; si la arquitectura cambia, cambia el aviso. **Pendientes del aviso:** su sección 10 pide mostrar el párrafo corto en las ventanas de datos (hoy solo está la línea con el link; el usuario no lo pidió todavía); plazo de conservación de pedidos y constancias (hoy no se borran nunca); desactivar en el panel de Voyage el uso de datos para entrenar.

### Varias personas en un mismo correo (2026-10-10)

Para tiendas con un solo correo que usan varias personas. Migración `026_operadores.sql`: `users.operadores text[]` (la lista de nombres de ese correo) y `orders.taken_by_name`.

- **Selector** (`components/operador-picker.tsx`) arriba del correo en el sidebar de `/admin` y `/ordenes` (va en `footerSlot`; superadmin y /quotes no). Se agrega un nombre desde ahí (`POST /api/me/operadores`, cualquier rol); `/api/me` trae `operadores`.
- **Quién lo está usando lo guarda cada dispositivo** (cookie `operador`, `orders-actions.ts`), no la DB: dos tablets con el mismo correo no chocan. Un nombre que ya no está en la lista cuenta como sin elegir.
- **Obligatorio solo si el correo tiene nombres** (decisión del usuario, 2026-10-10): con nombres y ninguno elegido, el selector se pinta en rojo ("¿Quién está usando la cuenta?") y "Tomar" queda deshabilitado ("Elige tu nombre para tomar"; `faltaOperador` en las 4 páginas de tableros). El backend también lo bloquea: `take_order` responde 409 si el correo tiene nombres y el `operador` no está en la lista. Sin nombres guardados, solo un "+ Agregar nombre" discreto y se toma con el correo, como antes.
- **Al tomar** (`orders_routes.take_order`, body `operador`), el nombre se vuelve a validar dentro del UPDATE (subconsulta). Las tarjetas dicen "Tomada por {nombre}" (si no hay nombre, el correo). `/stats` agrupa por `coalesce(taken_by_name, taken_by)`. Completar sigue siendo por correo.
- **Renombrar y borrar: solo el admin, en Equipo** (`PUT/DELETE /api/team/{email}/operadores`; el nombre va en el body o el query, nunca en el path). Renombrar corrige también las órdenes que ya tomó con el nombre viejo, en una sola sentencia; si el nombre nuevo ya existe, los junta. Borrar no toca el historial.

### Cupones

Cupones de descuento **por tienda** (2026-10-02; por pieza y por SKU 2026-10-05). Todos los planes con asistente, sin flag en `plans.py`. El admin los crea en `/admin/cupones` (`app/admin/cupones/`, buscador de SKUs en `sku-picker.tsx`); el cliente los escribe en `chat.html` (botón CUPÓN). Backend: `coupons_routes.py` (`/api/coupons` admin, `/public/coupons/check` cliente, `/api/coupons/products` para el buscador), `schema/017_coupons.sql` + `018_coupon_per_unit.sql`. El uso se cuenta solo al crear la orden (`orders_routes.create_order` → `db.create_order`, con el máximo de usos dentro del `UPDATE` para que dos clientes no se lleven el último).

- **Tipos:** `percent`, `fixed` y `per_unit` ($X por pieza). `skus` opcional en los tres (NULL = todos los productos): solo cuentan las líneas de esos SKUs. Una pieza nunca baja de $0 y el total tampoco.
- **La cuenta vive dos veces:** `coupons_routes.descuento` (la que vale, al crear la orden) y `cartDiscount` en `chat.html` (solo para mostrarla). Un cambio en una va en la otra en el mismo cambio, o el carrito enseña un descuento y la orden cobra otro. `python coupons_routes.py` es el self-check de la cuenta.
- **Decisiones del usuario:**
  - El precio de las product cards **nunca cambia**; con cupón puesto solo sale el aviso «Los precios finales con tu cupón se ven en el carrito». El descuento va en un **renglón aparte** del carrito. Por qué: el descuento puede depender de la compra mínima o del carrito completo, y un precio por tarjeta engañaría.
  - La compra mínima se compara contra **todo** el carrito, aunque el cupón sea de ciertos SKUs.
  - Si el carrito no trae ningún SKU del cupón: «Este cupón no es válido para estos productos», el cupón no se pone (o se quita del carrito) y se cobra el precio normal. Con el carrito vacío sí se acepta (todavía no hay contra qué comparar). El servidor responde 409 con lo mismo si llega a ordenar.
  - El buscador del admin filtra por **prefijo de SKU** (no por nombre), muestra nombre y precio.
  - **El agente no sabe de cupones** a propósito: nada en `agent.py`/`main.ipynb`. **Única excepción: el cupón de una campaña del en línea** (M15, `build_campaign`), por decisión del usuario.
  - El SKU de un cupón se valida contra el catálogo que **ve el chat** de esa tienda (`coupons_routes.validar_skus` → `db.catalog_ids_of`): el en línea con catálogo de una sucursal o de todas no tiene filas propias en `catalog_items` (hasta 2026-10-06 eso rechazaba todos sus SKUs).
- En una sucursal sin pedidos (ver «Tiendas sin pedidos») no hay botón CUPÓN y `/public/coupons/check` da 403.
- **Techo:** `/api/coupons/products` trae todo el catálogo del tenant y el navegador filtra. Con decenas de miles de productos por tienda, buscar en el servidor por tienda y prefijo.

### Pagos con NetPay (pagar con link)

El carrito de `chat.html` ofrece «Ordenar y pagar en mostrador» (lo de siempre) y, si el tenant guardó su llave **y esa sucursal (o el en línea) tiene el pago con tarjeta prendido**, «Pagar ahora con tarjeta» (2026-10-05). Todos los planes con asistente, sin flag en `plans.py`. Único módulo que habla con NetPay: `netpay.py`. **Desde M14 cobrar pasa por `pagos.py`** (proveedor modular, ver abajo); NetPay es el único proveedor hoy. Rutas: `orders_routes.py` (`pago: "link"` en `/public/orders`, `GET /public/orders/{id}`, aviso `POST /public/netpay/{tenant_id}`) y `branding_routes.py` (`PUT/DELETE /api/branding/netpay`). Migraciones `019_netpay.sql` + `020_netpay_tenant.sql` + `023_store_payment.sql`.

- **Prender/apagar y proveedor por fila de `stores`** (2026-10-05, decisión del usuario): en Pagos y facturas → «Pago con tarjeta» (antes en Marca), una fila por sucursal (su QR) y una por el en línea (solo si está prendido), cada una con la casilla «Pagar con tarjeta» (`stores.payment_link`, default true) y su menú de proveedor (`stores.payment_provider`). `PUT /api/branding/stores/{id}/payment` (admin y superadmin; la tienda tiene que ser del tenant). Arriba, la sección de la cuenta NetPay: la llave sigue siendo una por tenant. `pay_link` (`db._STORE_COLS`, `online_routes`) = casilla prendida **y** llave guardada; `_crear_link` vuelve a revisar la casilla (409) porque el chat cachea 60 s. Apagar el del en línea también apaga su envío (el envío solo se paga con tarjeta). `test_pago_con_tarjeta_por_tienda` lo fija.

- **Flujo:** el link se crea **antes** que la orden (si NetPay falla, no se gasta folio ni cupón; 502 y el carrito sigue). El chat muestra «Pagar $X» (un `<a target="_blank">`, no `window.open`, por el bloqueador de pop-ups) y consulta `GET /public/orders/{id}` cada 5 s hasta 30 min. Cuando el aviso confirma el pago: «Pagado. Pasa al mostrador con tu folio #N» + ticket con sello PAGADO. NetPay regresa al cliente a `<origen del chat>/<token>?orden=<id>` (`&cancelado=1` si no pagó), y `resumePayment` muestra lo mismo aunque sea otra pestaña.
- **Tablero:** una orden de link **sin pagar no sale** (aparece cuando se paga). Cada tarjeta lleva el sello «PAGADO CON TARJETA» (verde) o «COBRAR EN MOSTRADOR · $X» (ámbar). `responder(orden)` del asistente distingue mostrador, pagada y sin pagar (`agent.ORDEN`, espejo en `main.ipynb`).
- **Llave por tenant, no por sucursal:** una cadena cobra con una sola cuenta NetPay, y NetPay guarda **una sola dirección de aviso por llave**; con la llave por sucursal, la segunda pisaba el aviso de la primera y sus pagos nunca se marcaban pagados. El aviso busca la orden entre todas las sucursales del tenant; cada orden sigue siendo de su sucursal. La editan el admin y el superadmin (Pagos y facturas → «Cuenta NetPay»). Se guarda cifrada con Fernet (`tenants.netpay_secret`); el dashboard solo ve los últimos 4 (`netpay_key_hint`). Es la **llave privada de Checkout** (`sk_netpay_…`), en Spin Negocios Manager → Developers → Sandbox / API Keys Producción → Checkout.
- **El aviso no viene firmado:** no se le cree. Del aviso solo se toma qué sesión y qué transacción; `netpay.pago_valido` decide con `GET /v3/transactions/{id}` y la llave del tenant (aprobada `DONE`, mismo monto, `merchantReferenceCode` = id de la orden). El `UNIQUE` en `orders.netpay_transaction_id` impide que un pago marque dos órdenes. Idempotente.
- **Formato de la API:** el de la doc actual, «Netpay Checkout Hosted» (docs.netpay.com.mx/v1.2.1): `POST /v3.2/checkout/session/` con `linkType: NETPAY_CHECKOUT`, el link en `hostedCheckoutUrl` (`shortUrl`, del formato viejo, de respaldo), sin `billing` ni datos del cliente (el chat es anónimo; la página de NetPay se los pide). Un solo renglón por el total ya con cupón. La dirección de aviso se registra **sola** al guardar la llave, como el plugin oficial de NetPay para WooCommerce: `GET /v3/webhooks/` y luego `PUT` si ya hay una o `POST` si no. Nadie le escribe a NetPay.
- **Regreso al chat:** sale del `Origin` de la petición (cada cliente tiene su subdominio `<slug>.altavision.ai`), no de una variable de entorno.
- **Variables (Railway):** `NETPAY_KEY_SECRET` (llave Fernet; si se pierde, hay que volver a pegar todas las llaves) y `NETPAY_API_URL=https://suite.netpay.com.mx/gateway-ecommerce` (sin ella, sandbox). `API_PUBLIC_URL` (default `https://api.altavision.ai`) solo se cambia en local, por la URL de un túnel: NetPay no llega a localhost.
- **Probar en local:** `netpay_fake.py` (`uvicorn netpay_fake:app --port 8001` + `NETPAY_API_URL=http://localhost:8001`, `API_PUBLIC_URL=http://localhost:8000`) imita la API con una página de Aprobar/Rechazar; nunca se despliega. `python netpay.py` es el self-check offline.
- **Pendiente:** probar contra el sandbox real de NetPay (solo se ha probado con `netpay_fake.py`). Si la transacción real no trae `merchantReferenceCode`, se ajusta `pago_valido`. Techo: un link abandonado gasta folio y uso de cupón.


### Proveedor de pago modular (`pagos.py`, M14)

`stores.payment_provider` (CHECK, hoy solo `'netpay'`; uno por sucursal y uno por el en línea, migración 023 — antes era `tenants.payment_provider`, ya borrado) dice con qué se cobran los links. `pagos.PROVEEDORES = {"netpay": netpay}`: cada proveedor es un módulo con la interfaz de `netpay.py` (`crear_link`, `registrar_webhook`, `transaccion`, `pago_valido`, `cifrar`/`descifrar`, `Error`) y su llave en `tenants.<nombre>_secret`; `pagos.llave(fila)` la saca según el proveedor elegido. `orders_routes._crear_link` cobra por ahí; el aviso de pago es por proveedor (`/public/netpay/{tid}` se queda igual). En Pagos y facturas → «Pago con tarjeta», el menú de proveedor de cada fila (`PUT /api/branding/stores/{id}/payment`) y, arriba, el formulario de la llave. **Techo:** `pay_link` revisa la llave de NetPay directo (único proveedor); con un 2º, revisar la de `s.payment_provider` y mostrar un formulario de llave por proveedor. **Agregar uno:** el módulo, una entrada en `PROVEEDORES` y `NOMBRES`, su valor en el CHECK (migración nueva), sus columnas de llave, su ruta de aviso y su formulario. `python pagos.py` revisa que cada proveedor tenga la interfaz.

### Asistente en línea (M14)

Producto aparte: lo prende/apaga el superadmin en `/superadmin/[tid]` → link «En línea →» (junto a Catálogo y Marca) → `/superadmin/[tid]/en-linea`: activar/apagar y límite (`PUT /api/admin/tenants/{tid}/online`) y, prendido, la misma configuración que ve el admin (`OnlineSettingsForm` con `?tenant_id=`), **no** un flag de plan. `/api/me.features` trae `"online"` cuando está prendido. Para un tenant que solo compra esto existe el plan `en_linea` (sin asistente QR ni cotizaciones; sus sucursales existen para recoger y prestar catálogo). Migración `022_online.sql`.

- **Modelo: una fila más de `stores`** con `kind='online'` (máximo una por tenant, índice único parcial). Se crea al prenderlo por primera vez; apagarlo no la borra. Así reusa sin código nuevo: token, `/chat`, `events`, `orders` (folio propio), cupones (los suyos), fichas PDF, ajustes del asistente del superadmin, subida de CSV. No cuenta contra `max_stores` ni sale en QR/carteles. `/api/stores` la lista (con `kind`) solo mientras está prendido.
- **Ruteo:** `dashboard/middleware.ts` reescribe `/` de `<slug>.altavision.ai` a `/chat.html` (excepto `app`, `api`, `www`; el panel vive en `app.altavision.ai`). `chat.html` lee el slug del hostname y pide `GET /public/config?slug=`; la respuesta trae el `token` de la fila online y de ahí todo sigue por token. En local: `<slug>.localhost:3000` (o `?s=<slug>`); `chat.html` trata `*.localhost` como local para el `API_URL`.
- **Gating:** `db.load_store_by_token` sirve la fila online si `tenants.online_enabled` y el tenant está activo (no mira la feature `assistant`). **Límite de conversaciones** (`tenants.online_conv_limit`, lo pone el superadmin; vacío = sin límite): a diferencia de las sucursales, **corta**. `server._limite_alcanzado` responde 403 en `/public/config` y en `/chat` para sesiones nuevas (la que ya iba termina). Conteo cacheado 60 s (`db.online_conversations`).
- **Configuración** (`/admin/en-linea/configuracion`, en el menú «Tiendas y en línea», pestaña «Chat en línea»; el nombre y la bienvenida van en Marca; `online_routes.py`, `GET/PUT /api/online/settings`): nombre, descripción, **idioma del asistente** (`stores.language`, «Español (México)» / «Inglés (Estados Unidos)»; si el PUT no lo manda no se toca; cambia el asistente y también la interfaz de `chat.html`, ver "Idioma de chat.html"), zona horaria, teléfono de contacto, horario, link de aviso de privacidad; **catálogo** propio / de una sucursal / de todas (`catalog_mode`, `db._catalog_ids`: con "todas" un SKU repetido —precio y existencia— sale de la sucursal que subió su catálogo más recientemente, `catalog_updated_at`; mismo desempate en la analítica); **recogida** el cliente elige / sucursal fija, con rango de días; **envío** on/off, costo fijo, gratis desde $X (contra productos ya con cupón), rango de días, cobertura (solo texto, no bloquea). Todo llega al chat en `/public/config` → `online` (`db._online_config`). El envío solo se ofrece si está prendido **y** el en línea puede cobrar con link (su casilla de Marca → «Pagos con tarjeta» prendida y llave guardada).
- **Cerebro:** `build_system_store` con `channel == "online"` cambia `store_map` por `<online_orders>` (sucursales de recogida, envío, contacto) y dice que el cliente no está en la tienda. `SYSTEM_GENERIC` no cambia (caché compartida). Los textos fijos que decían "mostrador" tienen variante `es_online`/`en_online` (`agent._textos`) que manda al teléfono de contacto (`_contacto`) o a la sucursal: `VENDEDOR`, `ORDEN`, `FICHA` (`intro_sin_tarjetas`, `no_en_catalogo`), `RENDIMIENTO.sin_cuenta`, y el aviso de stock de la tarjeta. **No se espeja en `main.ipynb`**: el notebook es el prototipo del asistente de sucursal. `test_en_linea` lo fija.
- **Carrito en línea** (`chat.html`, mismo archivo, modo por `BRAND.channel`): primero **Recoger en tienda** / **Envío a domicilio** (cada uno con su rango de días); «Continuar» abre la hoja de datos: nombre, teléfono y correo siempre; sucursal si recoge; dirección completa si es envío (quién recibe, calle, núm. ext/int, colonia, CP, municipio, estado, referencias); si marcó «¿Necesitas factura?» en el carrito, también la constancia y el uso de CFDI (ver "Factura en el carrito"). Recoger: pagar en tienda o con tarjeta. **Envío: solo con tarjeta** (salvo con «Pedidos sin precio», ver "Prototipo Américas"). Mensajes y ticket dicen dónde recoge o cuándo llega.
- **Backend del pedido** (`orders_routes.en_linea`): todo sale de la configuración, nada del cliente (costo de envío, sucursal fija, fechas). Envío ⇒ `pago='link'` (también CHECK en la tabla, que además acepta `acordar`, ver "Prototipo Américas"); envío o datos de entrega desde una **sucursal** ⇒ 422 — el chat QR nunca hace envíos. Guarda `fulfillment`, `pickup_store_id`, `customer`, `shipping`, `shipping_cost` y `eta_from`/`eta_to` (la factura la agrega `factura()`) (fecha estimada fija al crearse, en la zona del en línea, días naturales). Total = productos − cupón + envío.
- **Pedidos en línea** (`/admin/en-linea`, y `/ordenes/en-linea` para empleados; `components/online-orders.tsx`, `GET /api/orders/online`): tabla con badges grandes de **ENTREGA** (ENVÍO / RECOGER + sucursal) y **PAGO** (PAGADO / POR PAGAR · EN TIENDA), factura, filtros, detalle con dirección y contacto, tomar → marcar enviado (paquetería y guía opcionales, `orders.carrier`/`tracking`) o entregado. Un link sin pagar no aparece (igual que mostrador). **Exportar Excel** (`GET /api/orders/online.xlsx`, `openpyxl`). Los de **recoger** salen también en el tablero de mostrador de su sucursal con badge EN LÍNEA, cliente y factura; los de envío no.
- **Analítica:** selector Todo / En línea / cada sucursal (`store_id=todo|online|<uuid>`, `analytics_routes._scope`). El en línea trae su analítica completa; "Todo" respeta el plan. **Consumo:** la fila online cuenta contra `online_conv_limit` en `/api/usage`.
- **Campañas (M15, 2026-10-06):** ver "Campañas (M15)" abajo.
- **Pendiente / techos:** con catálogo de "todas", un pedido se recoge en UNA sucursal aunque lleve productos de otra (lo resuelve la tienda con el cliente). Sin paquetería integrada: se envía a mano. El folio del en línea es aparte del de la sucursal (#1 en ambas): el badge EN LÍNEA los distingue en el mostrador. Aviso de privacidad nuevo pendiente (ver Privacidad).

### Factura en el carrito (2026-10-10)

El cliente pide factura desde el carrito, **en la sucursal y en el en línea**. Todos los planes con asistente, sin flag en `plans.py`: lo prende o apaga el admin (y el superadmin) con **un solo interruptor para todo el tenant** en Pagos y facturas → «Facturas» (antes en Marca; `tenants.invoice_enabled`, default false; `PUT /api/branding/invoice`, `invoice-toggle.tsx`). Llega al chat como `invoice` en `/public/config` (`agent.Store.invoice`, sin espejo en `main.ipynb`). Migración `027_factura.sql`.

- **Chat (diseño del handoff 9, 2026-10-10):** en el carrito, una tarjeta de opciones **fija arriba del total** (dentro del scroll quedaba abajo de los productos y no se veía; en el en línea, «Recoger / Envío» en el pie la tapaba: ahora va arriba de los productos, en el scroll) con el switch «Necesito factura» (solo con el interruptor prendido; sigue siendo `#cart-invoice-check`) y el renglón «Agregar cupón ›» (con cupón: «Cupón X» y el descuento en verde, más el link «Quitar cupón» abajo, porque la hoja del cupón no tiene cómo quitarlo). **Sucursal:** con factura, el botón dice «Continuar a datos de factura» (se esconde «Pagar ahora con tarjeta») y abre `#checkout-dialog` en **dos pasos en la misma hoja**: (1) nombre, teléfono y correo, «Continuar →» valida y no avanza si falta algo; (2) constancia, uso de CFDI y consentimiento, con el total y los botones de pago. **En línea:** paso 1 = recoger o dirección + contacto; con factura, el paso 2 es el mismo. Sin factura es un solo paso, sin barra de progreso. ‹ regresa un paso (del 1, al carrito); ✕ cierra y lo escrito se conserva. Los errores se pintan en cada campo (el formulario es `novalidate`: la burbuja del navegador casi no se veía en la hoja); Enter pasa al siguiente campo y nunca manda la orden. Teléfono: se ve como `55 1234 5678` y se manda con solo dígitos (quita la lada 52 del autollenado; el backend pide 10). Constancia: zona propia en lugar del «Choose Files» (el input sigue escondido), PDF o fotos, máximo 5, «Cambiar» reemplaza y «+ Agregar otra foto» suma (la cámara toma una hoja a la vez); las fotos se reducen con `resizeImage(file, 2000, 0.85)`. Uso de CFDI: G01, G03, I01, I02, I04, I08, S01 u «Otro» (texto libre). El consentimiento es obligatorio (decisión del usuario) y trae el link al aviso de privacidad; la línea «Usamos estos datos solo para tu pedido» solo sale sin factura. La hoja tiene alto fijo (no `max-height`: en Safari de iPhone el formulario quedaba aplastado) y, con el teclado abierto, `fitSheet()` la ancla al `visualViewport`.
- **Backend:** `orders_routes.factura()` valida (todo obligatorio con factura; nada sin ella; el tipo sale de los primeros bytes: PDF, JPEG o PNG; 5 MB por archivo y 10 MB en total; interruptor apagado → 422 aunque el chat cachee 60 s). En la sucursal, `en_linea()` deja pasar `customer` solo con factura. Los archivos van en el mismo JSON (base64) y `db.create_order` los inserta en `order_invoice_files` **en la misma transacción** que la orden. Guarda `cfdi_use` e `invoice_consent_at`.
- **Dónde vive la constancia:** en Postgres (`bytea`), **no** en Vercel Blob (sus URLs son públicas). Solo sale por `GET /api/orders/{id}/invoice-files/{file_id}` con sesión; otro tenant → 404. La descargan **todos los usuarios del tenant**, admin y empleados de cualquier sucursal (decisión del usuario; el tablero no filtra por sucursal). Nunca sale por `/public/*` ni llega al modelo (`test_factura_no_llega_a_claude`).
- **Tablero:** en el mostrador, el badge «Requiere factura · ver datos» abre dentro de la tarjeta el panel `components/factura-info.tsx` (contacto, uso de CFDI, archivos para descargar con `descargarConstancia`). En Pedidos en línea, el mismo panel en el detalle. Excel: columna «Uso de CFDI». Los pedidos en línea de antes, que solo traían la casilla, dicen «Sin datos fiscales: contáctalo».
- **Decisiones del usuario:** sin botón «Factura emitida» ni borrado: la constancia se queda con la orden. Sin advertencia junto al botón de foto del chat.
- **Techos:** la constancia no se borra nunca (falta el plazo de conservación del aviso). Una orden de link abandonada (sin pagar) guarda igual sus archivos. `test_factura` lo fija.

### Tiendas sin pedidos (2026-10-10)

Sucursales donde el asistente **solo responde preguntas**: sin «Agregar» en las tarjetas, sin carrito y sin CUPÓN. Todos los planes con asistente, sin flag en `plans.py`. Migración `029_store_orders.sql`: `stores.orders_enabled` (default true).

- **Decisiones del usuario:** lo prenden y apagan el admin y el superadmin, **por sucursal**, en Tiendas y en línea → pestaña de la sucursal → «Pedidos desde el chat» (antes en Marca; `tiendas.tsx`, `PUT /api/branding/stores/{id}/orders`). **Solo sucursales:** el en línea siempre vende (el endpoint le da 404 y `db._STORE_COLS` arma `orders` como `orders_enabled OR kind = 'online'`). El tablero de Órdenes no cambia: solo deja de recibir órdenes.
- **Chat:** `orders` en `/public/config`; con `false`, `syncProductRows` no pone «Agregar» ni el stepper («Calcular este» sí se queda) y `applyBrand` esconde `#cart-btn` y `#coupon-btn`.
- **Servidor:** `/public/orders` y `/public/coupons/check` responden 403 aunque el chat haya escondido los botones.
- **Cerebro:** `responder(agregar|carrito|orden)` contesta `agent.SIN_PEDIDOS` («pide en el mostrador»), y `build_system_store` de la sucursal agrega `_SIN_PEDIDOS_PROMPT`. Con pedidos prendidos, los bytes no cambian (caché). Sin espejo en `main.ipynb`. `test_sin_pedidos` lo fija.
- **Techos:** la fila de «Pagar con tarjeta» de una sucursal sin pedidos sigue saliendo en Pagos y facturas (no hace nada); en `/admin/cupones` se pueden crear cupones para ella (no se usan).

### Prototipo Américas: pedidos sin precio (2026-11-05)

El cliente pide antes de llegar, el chat no enseña precios ni cobra, y un vendedor le marca y confirma la orden. Plan: `PLAN-PROTOTIPO-AMERICAS.md`. Migración `031_prototipo_americas.sql`. **No depende del plan:** es un interruptor por cliente (`tenants.sin_precios`, default false) que solo ve el superadmin, en `/superadmin/[tid]/en-linea` → «Pedidos sin precio» (`PUT /api/admin/tenants/{tid}/sin-precios`). Tarda hasta 60 s en llegar al chat (caché de la tienda). Se pensó para Materiales Américas; apagado, todo sigue igual y el prompt de la tienda no cambia ni un byte (`test_prototipo_americas`). Mismo interruptor para sus sucursales y su en línea. Sin espejo en `main.ipynb`.

- **El precio no sale del servidor, no solo se esconde.** `show_product_card` manda `precio: None`, `search_catalog_queries` quita `price` de lo que ve el modelo (si no lo conoce, no lo puede decir), `/public/config` no manda costos ni plazos (`server._online_publico`), y `POST /public/orders` y `GET /public/orders/{id}` regresan sin montos. Pago con tarjeta: `pay_link` en falso y 409 si llega `pago: "link"`. Cupones: `/public/coupons/check` 403, el de la orden se ignora y la campaña llega sin cupón (enseñan montos). La orden sí guarda el precio del catálogo en `lines` y `total`, como referencia del vendedor.
- **Cerebro:** `_SIN_PRECIOS_PROMPT` en `build_system_store` y `_pedidos_en_linea(online, sin_precios)` sin costos, plazos ni pago. Una pregunta de precio es de producto: el modelo enseña la tarjeta, y la tarjeta dice «El vendedor te confirma el precio». Con solo «enseña la tarjeta», en vivo contestaba «Toca Agregar» sin tarjeta y «Solo te puedo ayudar con productos»; por eso el prompt nombra `agregar` y `fuera_de_tema`. `ORDEN_SIN_PRECIOS` responde `responder(orden)` según el estado, sin montos. Prueba en vivo (2026-11-05, 32 turnos, $0.09 en total con los recorridos del navegador): 0 precios en sucursal y en línea; en las dos preguntas ajustadas, 12/12 con tarjeta. Techo: «¿cuál es la más barata?» contesta preguntando para qué lo usa.
- **`chat.html`:** `BRAND.sinPrecios` pone `body.sin-precios`; `money()` regresa `""` en ese modo, así que ningún monto llega a la pantalla por ningún camino, y el CSS esconde los renglones vacíos. La hoja de datos, Recoger/Envío y los pasos de factura se reusan sin cambiarles campos (decisión del usuario): por eso sigue pidiendo correo y «Quién recibe». Lo que cambia: el botón final dice «Enviar pedido», Envío ya no exige tarjeta, no se prometen fechas, y el mensaje y el ticket dicen que un vendedor llama para confirmar.
- **Pedidos:** en el en línea, `orders.payment = 'acordar'`; esa columna marca el flujo y el panel no consulta el interruptor. En la sucursal la orden sigue siendo `mostrador`: solo se quitan los precios, sin teléfono, confirmación ni recordatorios (el cliente está ahí). `en_linea()`: sin costo de envío ni fechas. `build_lines`: un producto sin precio entra con $0 y lo cotiza el vendedor.
- **Confirmar es tomar:** `status='taken'` en un pedido `acordar` = confirmado. Se reusan `take_order`, su candado contra dos vendedores y el nombre obligatorio de un correo compartido; solo cambian las etiquetas (Sin confirmar / Confirmada). Lo único nuevo es `status='cancelled'`.
- **Panel:** `components/confirmacion.tsx` (tablero de Órdenes y Pedidos en línea): «Confirmar orden», «Ya llamé, sigue sin confirmar» (`POST /api/orders/{id}/followup`: guarda quién y cuándo) y «El cliente canceló» (`POST /api/orders/{id}/cancel`, motivo obligatorio de `MOTIVOS_CANCELACION`, copiados en `confirmacion.tsx`; también desde Confirmada). Los pedidos `acordar` de envío sí salen en el tablero, con dirección, liga para llamar y etiqueta ENVÍO/RECOGER; una cancelada sale del tablero y queda en Pedidos en línea y en el Excel (estado y «Motivo de cancelación»). El vendedor sigue viendo los precios del catálogo como referencia.
- **Recordatorios:** una sola regla SQL, `orders_routes._RECORDAR`: sin confirmar y pasaron `RECORDATORIO_MIN` (30) desde que llegó o `REPETIR_HORAS` (2) desde el último seguimiento. La usan `GET /api/orders/reminders` y `recordar` de cada orden. `components/recordatorios.tsx`: franja naranja arriba de todas las pantallas de `/admin` y `/ordenes`, consulta cada 30 s y al usar un botón (evento `orden-atendida`). Solo con `"sin_precios"` en `/api/me.features`. Sin sonido ni notificaciones del navegador: se ve solo con el panel abierto.
- **Analítica:** `analytics_routes._sections` → `confirmacion` (recibidos, confirmados, cancelados, sin confirmar, productos más cancelados con veces y piezas, motivos), solo si hay pedidos `acordar` en el rango; sección «Pedidos por confirmar» en `view.tsx`. Sin candado de plan. `orders_summary` y `/superadmin/estadisticas` no cuentan canceladas como pendientes. No va en el CSV.
- **Para prenderlo a un cliente:** el interruptor; «Facturas» en Pagos y facturas si quiere factura; y envío prendido en Tiendas y en línea. Antes de usarlo con clientes reales, llenar los corchetes de `privacidad.html` (ver "Privacidad").
- **Techos:** solo se guarda el último seguimiento, sin historial. Nada bloquea a dos vendedores que llaman al mismo cliente antes de confirmar. Pagos y facturas, Cupones y Campañas siguen saliendo en el panel de ese cliente, aunque ahí el pago y los cupones ya no hacen nada. «Ventas» y tickets de Analítica usan el precio de catálogo, no lo que se acordó por teléfono: el vendedor no captura el precio final. El test de `_RECORDAR` solo fija los tiempos; la regla se probó a mano contra Postgres.

### Campañas (M15)

Links `<slug>.altavision.ai/<campaña>` del asistente en línea, uno por oferta. Los crea el admin en `/admin/en-linea/campanas` (`campaigns_routes.py`, `/api/campaigns`, migración `025_campaigns.sql`). Solo con el en línea prendido; sin flag en `plans.py`.

- **Ruteo:** `middleware.ts` reescribe un segmento `^/[a-z0-9-]+$` del host del tenant a `chat.html`, salvo la forma de token de QR (`[a-z2-7]{8}`, que `next.config` sigue mandando a la sucursal) y las rutas del panel. Por eso un slug de campaña nunca tiene forma de token ni es una palabra reservada (`campaigns_routes.RESERVADOS`; CHECK en la tabla). `chat.html` lee la campaña del path (en local también `?c=`) y la pide en `/public/config?slug=&c=`; desconocida, inactiva o vencida = chat normal, sin error.
- **Lo que hace el link** (decisiones del usuario 2026-10-06): banner con imagen (o el logo), título y subtítulo propios en vez de la bienvenida (se queda arriba de la conversación); acento propio (`BRAND.accent`, el contraste lo calcula `applyBrand`); el cupón ya puesto en el carrito (`setCoupon`); y **el mensaje de la campaña se manda solo al abrir** (cada apertura y cada refresh = una conversación, también contra `online_conv_limit`). Al regresar de pagar (`?orden=`) no se manda otra vez.
- **El cupón se crea con la campaña** (en la misma sentencia SQL: los dos o ninguno). Es un cupón normal de la fila online (sale en `/admin/cupones`), código = slug en mayúsculas, con los términos de `coupons_routes.CouponTerms`. No se edita; activar/desactivar o cambiar el vencimiento de la campaña lo hace también en el cupón; borrar la campaña borra su cupón. `cargar` solo lo manda al chat si todavía se puede usar (`descuento(..., None, hoy)`).
- **Cerebro:** `chat.html` manda `campaign` en cada `/chat`; `server.chat_endpoint` la resuelve (`campaigns_routes.cargar`, caché 60 s) y pasa `replace(store, campaign=…)`. `agent.build_campaign` arma `<campaign>` (nombre, la oferta en palabras de la tienda, el cupón en palabras con SKUs y nombres del catálogo, compra mínima, vencimiento) y `_stream_kwargs` lo pone **al final del system, sin `cache_control`**: ya hay 4 marcas, la del historial lo cubre, y `SYSTEM_GENERIC`/`SYSTEM_STORE` no cambian (`test_campanas` lo fija). El agente puede decir en el `texto` de una tarjeta que el producto está en la oferta; el monto no (el candado de `$` de `_texto_prohibido` sigue). Solo en línea: **no se espeja en `main.ipynb`**.
- **Resultados:** al abrir, la sesión nueva se marca con un evento `campaign` (`query` = id de la campaña). Conversaciones = sesiones marcadas; pedidos y ventas = órdenes de esas sesiones, sin links sin pagar.
- **Imagen:** `POST /api/campaigns/{id}/image` (cuerpo crudo, ≤ 900 KB por el tope de las Server Actions) → `branding_routes.subir_blob` con sufijo (URL nueva por subida, sin caché vieja). Se sube después de crear la campaña.
- **Pendiente:** prueba en vivo con Claude (abrir el link ya llama al modelo); imagen contra Vercel Blob real. **Techos:** el texto de la oferta lo escribe el admin y va tal cual al prompt; el agente no tiene candado sobre lo que diga de la oferta más allá de "no prometas otros descuentos".

## ACID: siempre considerarlo

Todo cambio que escriba datos se diseña pensando en ACID (atomicidad, consistencia, aislamiento, durabilidad). Si una operación toca varias filas o tablas, va en una sola transacción (`async with conn.transaction()`, como `db.set_user_stores` o `db.create_order`). Si además toca un sistema externo (Auth0, NetPay, Vercel Blob…), el paso externo corre **dentro** de la transacción y antes del COMMIT: si falla, se hace ROLLBACK y no queda nada a medias. Nunca vale "lo de la base ya quedó y lo externo solo se reporta". Ejemplo: `auth.delete_user` (borrar un usuario en `/superadmin/[tid]` o `/admin/equipo`) borra la fila y la cuenta de Auth0 juntas; si Auth0 falla, responde 502 y el usuario sigue completo. Si no se puede lograr atomicidad total entre dos sistemas, dejar escrito qué estado queda en el peor caso y cómo se repara (comentario `ponytail:`). Hoy `invite_user` (alta) todavía no cumple: si el correo de Auth0 falla, el INSERT se queda.

## Mensaje de commit después de cada cambio

Al terminar cualquier cambio a archivos, cerrar la respuesta con un mensaje de commit listo para copiar (título corto + cuerpo con el qué y el porqué), aunque no se haya pedido. No hacer el commit: solo dar el mensaje. Sin comillas dobles en el mensaje.

**Antes del mensaje de commit, revisar si hay que actualizar este CLAUDE.md** y, si sí, hacerlo en el mismo cambio: una feature nueva, una regla nueva, un flujo que cambió, una decisión del usuario, un pendiente o un techo conocido. Lo que ya no es cierto se corrige o se borra, no se deja junto a lo nuevo. Si no hizo falta tocarlo, decirlo en una línea.

## Pruebas: siempre en el entorno local de dev

Toda prueba de un cambio (tests, `curl`, el navegador, el chat, el dashboard) se corre contra el **entorno local de dev** (`./dev.sh`: Postgres en `localhost:5433`, backend en `localhost:8000`, dashboard en `localhost:3000`; asistente en línea en `<slug>.localhost:3000`), **nunca contra producción** (`api.altavision.ai`, `app.altavision.ai`, `<slug>.altavision.ai`): producción no tiene los cambios sin desplegar, así que una prueba ahí no dice nada del cambio, y puede crear pedidos o datos reales. Pagos con `netpay_fake.py` (ver "Pagos con NetPay").
