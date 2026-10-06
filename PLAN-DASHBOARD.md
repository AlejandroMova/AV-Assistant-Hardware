# Dashboard altavision — plan de construcción

## Contexto

Hoy existe **el cerebro del asistente, single-tenant**: `hardware/server.py` sirve `POST /chat` con
`store_name`, `store_map` y `catalog.csv` hardcodeados a nivel módulo, sesiones en un dict en memoria,
CORS abierto, sin auth y sin base de datos. El chat del cliente final (`hardware/web/index.html`) tiene
un bloque `BRAND` que se edita a mano por tienda.

Los 9 requisitos pedidos son, en el fondo, **un CRUD multi-tenant sobre datos que hoy no existen en
ningún lado**. No hay dónde guardar un tenant, una tienda, un logo, un plan, ni un evento de búsqueda.
Por eso el orden de construcción no sigue el orden de la lista: casi todo depende de una fundación
(DB + multi-tenancy + auth) que hay que poner primero.

Resultado esperado: un backend multi-tenant en Railway, un dashboard Next.js en Vercel con dos niveles
(admin = retailer, superadmin = altavision), y el chat del cliente final servido por `store_id` desde
la misma configuración.

**Decisiones ya tomadas con el usuario:** branding por tenant · plan lo cambia solo superadmin ·
analítica por agregados SQL sin LLM · pagos como registro manual (sin Stripe).

---

## Arquitectura

```
QR impreso en tienda
        │  https://<tenant>.altavision.ai/<token>   (un QR por SUCURSAL)
        ▼
  chat.html (estático, Vercel)  ──GET /public/config──────┐   (brand + nombre, sin auth)
        │                                                 │   tenant = Host, sucursal = path
        └──POST /chat (SSE)───────────────────────────────┤   (ver "Esquema de URLs")
                                                          ▼
  Dashboard Next.js (Vercel) ──JWT Auth0──> FastAPI (Railway) ──> Postgres (Railway)
   /admin/*     (role=admin)                    │
   /superadmin/* (role=superadmin)              └──> Anthropic API (el cerebro de hoy)
```

**Reglas de frontera**
- `/chat/*` y `/public/*` son públicos (los usa un cliente en la tienda, no tiene cuenta).
- `/api/*` exige JWT de Auth0. El **tenant nunca viene del request** — sale de la fila `users` del
  `sub` del token. Un admin no puede leer otro tenant ni mandando el id a mano.
- Todo query a `catalog_items` / `events` / `stores` lleva `tenant_id` o `store_id` validado contra
  ese usuario. Es la regla que no se relaja por ningún módulo.

### Stack

| Pieza | Elección | Por qué |
|---|---|---|
| Backend | FastAPI, el mismo proceso de `server.py` | Recicla el cerebro sin reescribirlo (CLAUDE.md: "Reciclar antes de crear") |
| DB | Postgres en Railway, `psycopg` + SQL plano | 6 tablas no justifican ORM ni Alembic. Migraciones = archivos `.sql` numerados |
| Auth | Auth0: `@auth0/nextjs-auth0` en front, `pyjwt[crypto]` + JWKS en back | Sin Auth0 Actions ni custom claims: rol y tenant salen de nuestra DB, una sola fuente de verdad |
| Frontend | Next.js (App Router, TS) + Tailwind + shadcn/ui | CLAUDE.md; tokens de color copiados de `av-landing/tailwind.config.cjs` |
| QR | `qrcode` npm, SVG en el browser | La URL sale de `stores.qr_token` → no hay imagen que guardar, ni tabla `qr_codes`, ni blob storage |
| Chat del cliente | `web/index.html` movido a `public/chat.html` del app de Next | Sigue siendo estático; solo cambia de dónde lee `BRAND` |

### Layout de archivos

```
hardware/                          # backend (Railway) — crece, no se muda
  agent.py        # NUEVO: el cerebro. SYSTEM_GENERIC, tools, loop. Espejo de main.ipynb
  db.py           # NUEVO: conexión + queries
  server.py       # queda solo con rutas FastAPI
  schema/001_init.sql ...
  main.ipynb, tests.py, catalog.csv   # sin cambios de ubicación

dashboard/                         # NUEVO repo/carpeta (Vercel)
  app/(admin)/... app/(superadmin)/... app/api/auth/[auth0]/
  public/chat.html                 # movido de hardware/web/index.html
  lib/api.ts                       # fetch con el access token de Auth0
```

**Split de `server.py` en 3 archivos:** hoy son 531 líneas; con las rutas de 9 módulos pasaría de 1200.
Tres archivos, no más. **La regla de espejo de CLAUDE.md ("`server.py` es una copia de `main.ipynb`")
pasa a aplicar a `agent.py`** — hay que actualizar esa sección del CLAUDE.md en el M2.

### Schema

```sql
-- 001_init.sql
CREATE TABLE tenants (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  slug          text UNIQUE NOT NULL,               -- <slug>.altavision.ai — el link raíz (From Home)
  plan          text NOT NULL DEFAULT 'esencial',   -- esencial | pro | escala
  status        text NOT NULL DEFAULT 'activo',     -- activo | suspendido
  last_payment_at date, next_due_at date,           -- registro manual, sin Stripe
  brand_logo_url text, brand_accent text DEFAULT '#2bbffe',
  brand_navbar_bg text DEFAULT '#091147', brand_navbar_text text DEFAULT '#ffffff',
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stores (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES tenants ON DELETE CASCADE,
  name text NOT NULL, location text, language text NOT NULL DEFAULT 'Spanish (México)',
  qr_token      text UNIQUE NOT NULL,             -- <tenant>.altavision.ai/<token> — ver M4
  store_map     text,                                -- el mapa de pasillos de SYSTEM_STORE
  catalog_source text NOT NULL DEFAULT 'csv',        -- csv | api
  catalog_updated_at timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- El superadmin pre-autoriza un email; el sub de Auth0 se enlaza en el primer login.
-- Así no se usa la Management API de Auth0 para nada.
CREATE TABLE users (
  email      text PRIMARY KEY,
  auth0_sub  text UNIQUE,
  role       text NOT NULL,                          -- admin | superadmin
  tenant_id  uuid REFERENCES tenants ON DELETE CASCADE,  -- NULL para superadmin
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog_items (
  store_id uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  sku text NOT NULL, name text, description text, category text, brand text,
  price numeric, stock integer, image text,
  PRIMARY KEY (store_id, sku)
);

CREATE TABLE events (
  id bigserial PRIMARY KEY,
  store_id uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  session_id text NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(),
  kind text NOT NULL,             -- user_message | search
  query text,                     -- texto del cliente, o la query del tool
  results_count integer,          -- solo kind='search' — 0 = no lo tenemos
  skus jsonb                      -- SKUs devueltos, para cruzar categorías
);
CREATE INDEX ON events (store_id, ts DESC);
```

Migraciones: archivos `schema/NNN_*.sql` aplicados en orden por un `db.migrate()` al arrancar, con una
tabla `_migrations` de una columna. *ponytail: es lo mínimo que no rompe; subir a Alembic solo si el
schema empieza a cambiar semanal.*

---

## Esquema de URLs

```
https://chiconcuac.altavision.ai            → From Home  (raíz del tenant, sin token)
https://chiconcuac.altavision.ai/9f3k2m8q   → QR de la sucursal Centro
https://chiconcuac.altavision.ai/4b7xq2np   → QR de la sucursal Norte
```

**Un subdominio por cliente, un token por sucursal.** El `Host` identifica al tenant, el path identifica
la sucursal. **Cada sucursal tiene su propio QR** y por lo tanto su propio token — nunca se comparte uno
entre sucursales, porque cada una tiene catálogo, `store_map` y analítica propios.

El subdominio (no `altavision.ai/cliente`) porque `CLAUDE.md:9` vende "un link con su marca";
`altavision.ai/asistente` ya es la landing; y cada tenant queda en su propio origen, con lo que el
`localStorage` del chat se aísla sin escribir código. En Vercel es un wildcard `*.altavision.ai` +
middleware leyendo el `Host`.

**El token es opaco, no un nombre legible.** No es para evitar que alguien comparta el link — eso no se
puede impedir: la cámara de un teléfono abre el navegador sin `Referer`, igual que un link pegado, y
además la URL le queda al cliente en el historial desde que escanea. Es para poder **rotarlo**:
`POST /api/admin/stores/{id}/rotate-token` genera uno nuevo, se reimprime ese cartel y todas las copias
viejas mueren, incluidas las que viven en historiales ajenos. Esa palanca solo existe si el token nunca
fue un nombre adivinable, y no se puede agregar después sobre carteles ya impresos.

**Actualización 2026-10-05: From Home ya se construyó como "Asistente en línea" (M14, abajo).** Lo de este
párrafo queda como historia. **From Home no se programa por ahora — decisión tomada.** `CLAUDE.md:7-17` lo define como producto
aparte incluido en el plan Pro, y se construirá cuando haya un cliente que lo contrate. Lo que sí queda
hecho desde ahora es **la ruta reservada**: la raíz del subdominio existe y no sirve el chat de ninguna
sucursal. Que el esquema de URLs ya la contemple es justo lo que hace que después sea un cambio chico
— el trabajo real será en el cerebro (`search_catalog` devolviendo en qué sucursal está cada
resultado), no en el ruteo ni en el schema.

Mientras tanto, la raíz responde una página simple con la marca del tenant y sus sucursales. Ese es el
comportamiento por default, no un placeholder que haya que reemplazar.

---

## Concurrencia

Varias conversaciones a la vez — y varias en la misma tienda — es el caso normal, no el borde:
un QR en un pasillo un sábado son N clientes simultáneos en el mismo `store_id`. Esto cambia cosas
concretas del código de hoy.

### Lo que NO es problema (varias conversaciones en la misma tienda)

- `CATALOG` / `CATALOG_BY_SKU` son **solo lectura** después de cargar. N conversaciones leyendo el mismo
  catálogo no se pisan; no hace falta ningún lock.
- `search_catalog`, `calculate` y `show_product_card` no guardan estado entre llamadas.
- El `session_id` sale de `crypto.randomUUID()` en el `localStorage` de cada teléfono
  (`index.html:262-266`), así que dos clientes en la misma tienda **nunca** comparten historial.
- Cada conversación es una llamada independiente a la API de Anthropic. No hay noción de "sesión"
  del lado de Anthropic: el historial lo mandamos nosotros completo en cada request. Concurrencia
  entre conversaciones distintas es, para la API, simplemente requests distintos.

**Una regla de disciplina que sí hay que respetar** (M3, recarga de catálogo): al subir un CSV nuevo se
**reemplaza el objeto `store`** en el caché, nunca se muta la lista en su lugar. Un
`CATALOG.clear()` + `extend()` haría que un `search_catalog` en vuelo vea un catálogo vacío a media
respuesta. Reemplazar el objeto deja a las conversaciones en curso terminando con el catálogo con el
que empezaron, que es el comportamiento correcto. Cero código extra, solo no hacer lo incorrecto.

### Problema 1 — el techo real son 40 hilos, y no es la API

`chat_endpoint` es `def` (sync) y `responder_stream` es un generador sync. Starlette corre endpoints
sync en el threadpool de anyio, **40 hilos por default** (verificado en el venv del proyecto), y
`StreamingResponse` sobre un iterador sync se itera en ese **mismo** threadpool.

Cada conversación ocupa un hilo **durante todo el loop**: hasta `MAX_TURNS=10` idas a la API más lo que
tarde `web_search`. Un turno con búsqueda web son 15-30s. O sea:

- Techo de ~40 conversaciones concurrentes, y la 41 se forma en cola sin timeout — el cliente ve el
  spinner colgado, no un error.
- El threadpool es **compartido con todas las rutas sync**: 40 clientes chateando dejan `/api/*` sin
  hilos. Un tenant ocupado tumba el dashboard de todos los demás.

**Fix (va en M2):** `async def` + `AsyncAnthropic` + `client.messages.stream()` async. El loop es I/O puro
— espera a la API, no calcula. Con async, 40 conversaciones son 40 corrutinas sobre un event loop, no 40
hilos, y el techo pasa a ser el rate limit de Anthropic en vez de un número arbitrario de anyio.
`search_catalog` sobre unos miles de filas son microsegundos y no bloquea el loop de forma apreciable;
si algún catálogo llega a ~100k filas, ahí sí `await anyio.to_thread.run_sync(...)`. Es el momento
correcto de hacerlo porque M2 ya reescribe esas funciones.

*Mantener `client` como una sola instancia a nivel módulo.* Un cliente por request crea un pool de
conexiones nuevo cada vez y agota sockets.

### Problema 2 — doble tap rompe la sesión de forma permanente

`SESSIONS[session_id]` es un dict plano. Si el cliente da doble tap en enviar (un teléfono, de pie, en un
pasillo — pasa), o abre dos pestañas: los dos requests leen el **mismo** `historial`, corren en paralelo,
y el último en terminar pisa al otro. Se pierde un turno.

Y hay una forma peor de fallar: si el turno perdido dejó un `tool_use` sin su `tool_result`, la API
**rechaza el siguiente request con 400** y esa sesión queda rota para siempre. El cliente no puede seguir
y no hay mensaje de error que se lo explique. Es el bug más feo de la lista porque es silencioso.

**Fix (va en M2):** un `asyncio.Lock` por `session_id`; el segundo request espera al primero. Además el
frontend deshabilita el botón mientras hay un turno en vuelo — pero eso es UX, no correctitud: el
backend serializa igual. No confiar en el frontend para esto.

### Problema 3 — los rate limits de Anthropic son por organización, no por tienda

Hay **una sola** `ANTHROPIC_API_KEY`, así que RPM / ITPM / OTPM son de la cuenta y se comparten entre
todos los tenants. Una ferretería grande un sábado consume la cuota y las demás tiendas empiezan a
recibir 429. Esto es un riesgo de negocio, no solo técnico: un cliente degrada el servicio de otro.

Hoy `except APIError` (`server.py:463`) atrapa el 429 junto con todo lo demás y contesta "Se me trabó la
conexión, ¿me repites la pregunta?" — **mata el turno** por algo que es transitorio y se resuelve solo.

Fixes, en orden de esfuerzo:

1. **Chain de excepciones específico** en vez del `except APIError` genérico (la doc del SDK lo pide
   explícitamente): `RateLimitError` → "hay mucha demanda, dame unos segundos" **conservando el
   historial**; `APIConnectionError` → transitorio, reintentar; `BadRequestError` (400) → es un bug
   nuestro, loggear con `session_id` y **no** reintentar. Hoy los tres dan el mismo mensaje.
2. **`max_retries=4`** en el constructor del cliente (default 2). El SDK ya respeta el header `retry-after`.
3. **Timeout por request de ~60s** (`client.with_options(timeout=60.0)`). El default del SDK son
   **10 minutos** — nadie espera 10 minutos parado en un pasillo, y mientras tanto ocupa una corrutina.
4. **Semáforo global** (`asyncio.Semaphore(N)`, N por env) alrededor de la llamada a la API. No busca
   respetar el límite con exactitud, sino que la sobrecarga se degrade **en cola** en vez de en 429s.
5. **Loggear `x-ratelimit-remaining-*`** de las respuestas. Es lo que avisa *antes* de que empiecen los
   429, en vez de enterarse por un cliente molesto.

*Upgrade path cuando el volumen lo justifique:* una API key por tenant grande. Aísla el blast radius y
da atribución de costo por cliente gratis. No construirlo hoy.

### Problema 4 — prompt caching bajo concurrencia

Dos hechos de la documentación, y el segundo cambia cómo hay que ver el caching en este producto:

**(a) Los requests concurrentes en frío no comparten caché.** Una entrada es legible solo después de que
la primera respuesta *empieza a streamear*; N requests paralelos con el mismo prefijo pagan **todos**
cache-write y ninguno lee. 5 clientes entrando a la misma tienda en frío = 5 escrituras a 1.25×.
Se resuelve con **pre-warming**: un request `max_tokens: 0` al cargar el store en caché, que escribe el
prefijo y devuelve de inmediato.

**Pero hoy sería un no-op.** El `CLAUDE.md` ya lo documenta: `tools + system` van en ~1900 tokens y el
mínimo cacheable de Haiku 4.5 son 4096, así que los `cache_control` no cachean nada. **No construir el
pre-warming hasta que el prefijo pase de 4096 tokens o el modelo default se mueva a Sonnet 5** (piso
1024). Queda escrito como condicional, no como tarea.

**(b) Los cache reads no cuentan para el rate limit de input tokens** en la Claude API (Haiku 3.5 es la
única excepción documentada; Haiku 4.5 no lo es). Esto convierte al caching de "ahorro de dinero" en
**"techo de concurrencia"**: cuando el prefijo supere los 4096 tokens, los reads dejan de consumir ITPM y
la capacidad concurrente real de la cuenta sube. Es el argumento más fuerte para crecer el contenido
estable del prompt o mover el default a Sonnet 5 — y es una razón nueva, distinta del costo, que no
estaba considerada en la sección de caching del `CLAUDE.md`.

### Regla de escalado horizontal (precondición, no optimización)

`SESSIONS` es un dict **en proceso**. Con **1 instancia** de Railway está bien y así se queda.

En el momento que se escale a **2+ instancias**, un cliente cuyo segundo mensaje aterrice en la otra
instancia pierde toda la conversación — y no de forma limpia: arranca de cero, sin saludo, sin contexto.
**Escalar horizontalmente sin mover `SESSIONS` a Redis o Postgres primero rompe las sesiones en
producción de forma no obvia.** El trigger para migrar el historial es "vamos a poner una segunda
instancia", no "hay muchos usuarios".

El caché de stores con TTL de 60s (M2) sí tolera multi-instancia — por eso es TTL y no invalidación
explícita. El que no tolera es `SESSIONS`.

---

## Módulos

Cada módulo es una unidad de trabajo para un agente. **Un agente lee su módulo + este encabezado + el
`hardware/CLAUDE.md`, y nada más.** El campo "No construir" es tan vinculante como el contrato.

### MC — Blindar el chat actual (concurrencia y robustez)
**Depende de:** nada. **Va ANTES de M0.** **Toca solo `hardware/server.py` + `tests.py`.**

Estos no son preparativos para el dashboard: son **bugs en el código que corre hoy** para la tienda que
ya está en producción. Se arreglan primero, contra un solo store, donde se pueden verificar en
aislamiento — sin DB, sin Auth0, sin multi-tenancy. Si se metieran dentro de M2, el módulo más riesgoso
del plan cargaría además seis cambios de concurrencia, y cuando algo fallara no se sabría cuál fue.

MC cambia la **forma** del loop (sync→async, locking, errores). M2 cambia de **dónde salen los datos**
(globals → objeto por store). Son ejes ortogonales sobre la misma función, y hacer MC primero significa
que M2 porta código ya correcto en vez de arrastrar los bugs a una superficie más grande.

**No hay que replicar nada de MC a `main.ipynb`.** El `CLAUDE.md` ya lo resuelve: `responder_stream` es
*"transporte, no cerebro"*. La regla de espejo aplica a system prompts, tools y forma del loop — no a
async, locks ni manejo de errores HTTP. No meter `asyncio` al notebook.

#### MC.1 — async de punta a punta

`chat_endpoint` es `def` sync y `responder_stream` es un generador sync → los dos corren en el
threadpool de anyio (40 hilos, compartidos con TODAS las rutas sync). Ver "Problema 1" arriba.

Verificado contra el SDK instalado (`anthropic` 0.122.0): `AsyncAnthropic.messages.stream()` devuelve un
`AsyncMessageStreamManager` (`async with`), `AsyncMessageStream` soporta `async for event in stream`, y
`get_final_message()` es corrutina (`await`).

```python
client = anthropic.AsyncAnthropic(max_retries=4, timeout=60.0)

async def responder_stream(historial, texto_usuario):   # async generator
    async with client.messages.stream(...) as stream:
        async for event in stream: ...                  # mismos content_block_start
        message = await stream.get_final_message()

@app.post("/chat")
async def chat_endpoint(req):
    async def eventos(): ...                            # async generator
    return StreamingResponse(eventos(), media_type="text/event-stream")
```

Los tres tools (`search_catalog`, `calculate`, `show_product_card`) **se quedan sync** y se llaman
directo: son microsegundos sobre una lista en memoria. *ponytail: si un catálogo llega a ~100k filas,
`await anyio.to_thread.run_sync(...)` sobre `search_catalog` — no antes.* Cuando M2 meta escrituras a
Postgres dentro del loop, ésas sí necesitan `psycopg.AsyncConnection` o `to_thread`.

#### MC.2 — sesiones: lock por sesión + expiración

Cierra dos agujeros a la vez: el doble tap que rompe la sesión ("Problema 2") y una **fuga de memoria
que ya existe hoy** — cada escaneo de QR crea un `session_id` nuevo en `SESSIONS` y nada lo borra nunca.

```python
@dataclass
class Session:
    historial: list
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_seen: float = field(default_factory=time.monotonic)

SESSIONS: dict[str, Session] = {}
SESSION_TTL = 3600   # un cliente parado en un pasillo no vuelve al día siguiente

def get_session(session_id):
    now = time.monotonic()
    # ponytail: barrido inline O(n) por request. Hoy son decenas de sesiones vivas;
    # si llegan a miles, pasar a heap por last_seen (o a Redis, ver regla de escalado).
    for sid, s in list(SESSIONS.items()):
        if now - s.last_seen > SESSION_TTL and not s.lock.locked():
            del SESSIONS[sid]        # el guard del lock evita matar un turno en vuelo
    ...
```

**El lock se toma DENTRO del generador `eventos`, no en `chat_endpoint`** — `StreamingResponse` corre el
generador de forma perezosa, después de que el endpoint ya regresó; tomarlo en el endpoint no serializa
nada. Y como el segundo request se queda esperando en silencio, se avisa antes:

```python
async def eventos():
    if sess.lock.locked():
        yield sse({"status": "Espera, sigo con lo anterior…"})   # el front ya pinta status
    async with sess.lock:
        ...
```

#### MC.3 — errores tipados + la invariante que evita la muerte permanente

**Invariante: un turno que falla deja el historial exactamente como estaba antes del turno.** Nunca un
estado parcial con un `tool_use` sin su `tool_result` — eso es lo que provoca el 400 permanente.
El código de hoy **ya cumple** esta invariante (`responder_stream` arma `messages` como copia local y el
path de error hace `yield ... list(historial)`), pero lo cumple por accidente y nadie lo prueba. MC la
vuelve explícita y le pone test, para que ningún refactor futuro — empezando por M2 — la rompa sin ruido.

Chain de excepciones en vez del `except APIError` de `server.py:463`, que hoy le da el mismo mensaje a
tres fallas muy distintas:

| Excepción | Qué es | Qué hacer |
|---|---|---|
| `RateLimitError` | 429, transitorio, culpa del volumen | "Hay mucha demanda ahorita, dame unos segundos" — el SDK ya reintentó 4 veces respetando `retry-after` |
| `APIConnectionError` | red | El mensaje de hoy ("se me trabó la conexión") |
| `BadRequestError` | 400 — **bug nuestro** | `log.exception` con el `session_id` **y resetear `sess.historial`** |
| `APIStatusError` | el resto (500/529) | Mensaje genérico |

El reset en el 400 es la **salida de emergencia** para las sesiones que ya quedaron corruptas antes de
este arreglo: sin él, un cliente con un `tool_use` huérfano en su historial sigue atorado para siempre
aunque el lock ya impida que vuelva a pasar.

#### MC.4 — presión hacia la API: semáforo, timeout, deadline

```python
API_SEM = asyncio.Semaphore(int(os.getenv("ANTHROPIC_MAX_CONCURRENCY", "20")))
```

El semáforo envuelve **solo el bloque del stream**, no la ejecución de tools — así la sobrecarga se
degrada en cola en vez de en 429s, sin retener cupo mientras corre código local. (`web_search` sí queda
adentro: es un server tool, corre dentro de la llamada.)

**Y un deadline total del turno.** `timeout=60.0` es por intento, y con `max_retries=4` el peor caso son
~300s por llamada × `MAX_TURNS=10`. Nadie espera eso de pie en un pasillo:

```python
async with asyncio.timeout(120):     # stdlib, 3.12 — verificado
    async for paso in responder_stream(...): ...
```

#### MC.5 — ver el rate limit antes de que duela

`AsyncMessageStream.response` es la respuesta httpx (verificado), así que los headers están a mano.
Loggear los que matcheen `ratelimit` en vez de nombrar uno solo — es una línea y es robusto al prefijo
exacto (`anthropic-ratelimit-*` vs `x-ratelimit-*`, que no dejé fijado):

```python
log.info("ratelimit %s", {k: v for k, v in stream.response.headers.items() if "ratelimit" in k})
```

Es lo que avisa *antes* de los 429, en vez de enterarse por un cliente molesto.

#### MC.6 — tests

`tests.py` ya corre sin llave y sin internet contra un `chat` falso, y `asyncio.run()` es stdlib —
no hace falta `pytest-asyncio` ni ninguna dependencia nueva. Tres pruebas:

- `test_lock_serializa`: dos `responder_stream` concurrentes con el MISMO `session_id` se serializan y
  los dos historiales quedan válidos. Con el dict pelado de hoy, esta prueba falla.
- `test_error_no_corrompe_historial`: un `chat` falso que revienta con `RateLimitError` **después** de un
  `tool_use` → el historial devuelto es idéntico al de entrada. Es la invariante de MC.3.
- `test_sesion_activa_no_se_barre`: una sesión vencida pero con el lock tomado sobrevive al barrido.

**No construir:** Redis, colas, workers, métricas con Prometheus, circuit breakers. Todo MC son ~80 líneas
sobre `server.py` usando solo stdlib y lo que el SDK ya trae.

**Aceptación:** `python tests.py` pasa con las tres pruebas nuevas. Prueba manual: 20 sesiones simultáneas
contra el backend terminan las 20 con su historial correcto, y el dashboard (cuando exista) responde
mientras tanto. Doble tap en el botón de enviar no rompe la conversación.

---

### M0 — Fundación: DB + Auth0
**Depende de:** MC (que es independiente, pero va antes). **Bloquea:** todo lo demás.

- Provisionar Postgres en Railway; `db.py` con pool de `psycopg`, `migrate()`, y helpers `query`/`execute`.
- `001_init.sql` con el schema completo de arriba.
- Auth0: una API (audience `https://api.altavision.ai`) y una SPA/Regular Web App para el dashboard.
- `auth.py`: dependencia FastAPI `current_user()` — verifica RS256 contra el JWKS de Auth0 (cacheado),
  saca el `email` del token, busca la fila en `users`; si `auth0_sub` es NULL lo enlaza; si no hay fila,
  **403** (no auto-registro). Devuelve `{email, role, tenant_id}`.
- `require_superadmin()` como segunda dependencia.
- `GET /api/me` → `{email, role, tenant, plan, features}`.
- Next.js: `@auth0/nextjs-auth0`, middleware que protege `/admin/*` y `/superadmin/*`,
  `lib/api.ts` que adjunta el access token a cada fetch.
- Seed: un superadmin con el email del usuario (`alexmova13@gmail.com`) insertado por `db.migrate()`
  si la tabla `users` está vacía.

**No construir:** ninguna pantalla de producto. M0 termina cuando login funciona y `/api/me` responde.
**Aceptación:** login por Auth0 → `/admin` muestra el JSON de `/api/me`. Un email no pre-autorizado recibe 403.

#### Estado de la implementación (2026-08-30)

Construido: `hardware/schema/001_init.sql`, `db.py`, `auth.py`, `GET /api/me` + lifespan en
`server.py`, `docker-compose.yml`. Scaffold `dashboard/` (Next 14 + `@auth0/nextjs-auth0` v3)
**sin `npm install` todavía** (Node 18 en la máquina de dev).

Decisión de arranque: **Postgres local por docker + Auth0 en stub**. Lo que corre local y
**cambia cuando exista el tenant Auth0**:

| Ahora (local, stub) | Cuando haya Auth0 real |
|---|---|
| `hardware/.env`: `DEV_AUTH_BYPASS=<email>` — salta el JWT, identidad por header `X-Dev-Email`. El lookup en `users` y el 403 corren igual. | Borrar `DEV_AUTH_BYPASS`; setear `AUTH0_DOMAIN` + `AUTH0_AUDIENCE`. |
| `dashboard/.env.local`: `DEV_AUTH_EMAIL=<email>`; `middleware.ts` deja pasar. | Llenar `AUTH0_*` (secret, base url, issuer, client id/secret, audience); borrar `DEV_AUTH_EMAIL`. `middleware.ts` y `lib/api.ts` cambian de rama solos al ver `AUTH0_ISSUER_BASE_URL`. |
| Postgres en `localhost:5433` (docker-compose; 5432 suele estar ocupado). | `DATABASE_URL` del plugin de Postgres de Railway. |
| Duda abierta: el access token de una API custom de Auth0 no trae `email`. `auth.py` cae a `/userinfo`. | Resolver al cablear Auth0 — `/userinfo`, o key por `sub`, o un claim. |

#### Cómo probar M0 localmente

```bash
cd hardware
python -m venv ../venv && ../venv/bin/pip install -r requirements.txt   # primera vez
docker compose up -d db                 # Postgres 16 en localhost:5433
../venv/bin/python db.py                # aplica schema/*.sql + siembra el superadmin (idempotente)
../venv/bin/python tests.py             # checks del cerebro — sin DB, sin llave, sin internet
../venv/bin/python auth.py              # self-check offline de la verificación RS256
../venv/bin/uvicorn server:app --reload # :8000 — db.migrate() corre en el startup
```

Con el server arriba (`hardware/.env` tiene `DEV_AUTH_BYPASS=alexmova13@gmail.com`):

```bash
curl -s localhost:8000/api/me | python3 -m json.tool
#   -> 200  {"email":"alexmova13@gmail.com","role":"superadmin","tenant":null,"plan":null,"features":[]}

curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Dev-Email: nadie@ejemplo.com' localhost:8000/api/me
#   -> 403  (email no pre-autorizado — no hay auto-registro)

curl -s -o /dev/null -w '%{http_code}\n' -XPOST localhost:8000/chat \
  -H 'content-type: application/json' -d '{"session_id":"t1","message":"hola"}'
#   -> 200  (el cerebro de MC sigue vivo)
```

Dashboard (opcional, requiere `npm install` — puede pedir Node 20 para v3/v4, ver
`dashboard/README.md`): `cd dashboard && cp .env.local.example .env.local && npm run dev`
→ `http://localhost:3000` redirige a `/admin`, que pinta el JSON de `/api/me`.

---

### M1 — Superadmin mínimo (crear tenant, tienda, usuario)
**Depende de:** M0. **Bloquea:** M2–M9 (sin un tenant no hay nada que probar).

Solo el CRUD que desbloquea a los demás. La vista completa de superadmin es M9.

```
POST/GET  /api/admin/tenants            {name, slug, plan}
POST/GET  /api/admin/tenants/{id}/stores {name, location, language, store_map}
                                        # qr_token se genera solo, no se pide
POST      /api/admin/users              {email, role, tenant_id}
```
Todas con `require_superadmin()`. Pantalla `/superadmin`: tabla de tenants + formulario de alta,
detalle de tenant con sus tiendas y usuarios.

**No construir:** edición de plan, fechas de pago, analítica cruzada — eso es M9.
**Aceptación:** crear tenant "Ferretería Chiconcuac" + su tienda con el `store_map` real de
`server.py:26-36`, y un usuario admin. Ese admin entra y ve su tenant, no otros.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local:

- `hardware/admin_routes.py` — `APIRouter(prefix="/api/admin", dependencies=[require_superadmin])`
  con: `GET/POST /tenants`, `GET /tenants/{tid}` (tenant + sus users embebidos),
  `GET/POST /tenants/{tid}/stores`, `POST /users`. `qr_token` = 8 chars base32 opacos,
  generado en el INSERT de la tienda. Validación: plan/rol contra un set, slug `^[a-z0-9-]+$`,
  409 en slug/email duplicado, 422 si un `admin` no trae `tenant_id`. Self-check offline en
  `python admin_routes.py`.
- `server.py`: `import admin_routes` + `app.include_router(admin_routes.router)`. `tests.py`
  sigue verde (no toca el cerebro).
- `dashboard/`: `lib/api.ts` gana `apiPost` (headers compartidos con `apiGet`).
  `app/superadmin/page.tsx` (tabla + alta de tenant), `app/superadmin/[tid]/page.tsx`
  (tiendas + usuarios + altas), `app/superadmin/actions.ts` (server actions →
  `apiPost` + `revalidatePath`). Estilos inline como `/admin` — Tailwind/shadcn no
  están instalados y M1 no los pide. **Front sin correr**: `npm install` sigue
  pendiente (Node 18 en la máquina), igual que en M0.

Prueba manual del backend (con `DEV_AUTH_BYPASS`):

```bash
cd hardware && DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --port 8010
SA='-H X-Dev-Email:alexmova13@gmail.com'
TID=$(curl -s $SA -H content-type:application/json -XPOST localhost:8010/api/admin/tenants \
  -d '{"name":"Ferretería Chiconcuac","slug":"chiconcuac"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s $SA -H content-type:application/json -XPOST localhost:8010/api/admin/tenants/$TID/stores \
  -d '{"name":"Sucursal Centro","location":"Chiconcuac, Edomex","store_map":"..."}'
curl -s $SA -H content-type:application/json -XPOST localhost:8010/api/admin/users \
  -d "{\"email\":\"admin@chiconcuac.com\",\"role\":\"admin\",\"tenant_id\":\"$TID\"}"
curl -s -H 'X-Dev-Email: admin@chiconcuac.com' localhost:8010/api/me       # -> tenant "Ferretería Chiconcuac"
curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Dev-Email: admin@chiconcuac.com' \
  localhost:8010/api/admin/tenants                                          # -> 403
```

---

### M2 — Chat multi-tenant (el refactor central)
**Depende de:** M1. **Bloquea:** M3, M5, M7.

El módulo con más riesgo: toca el cerebro. Es exactamente el refactor que `hardware/CLAUDE.md` deja
pendiente en "Multi-tenant real (store_id, un solo backend, N tiendas)".

1. Extraer a `agent.py`: `SYSTEM_GENERIC`, los 4 schemas de tools, `calculate`, `show_product_card`,
   `search_catalog`, `responder_stream`. **`SYSTEM_GENERIC` no se toca** — es idéntico para toda tienda
   y es el bloque de cache compartido (ver CLAUDE.md, "Prompt caching multi-tenant").
2. Los globals `CATALOG` / `CATALOG_BY_SKU` / `SYSTEM_STORE` dejan de ser globals y pasan como argumento:
   `responder_stream(historial, texto, store)` donde `store` es un dataclass
   `{id, name, location, language, store_map, catalog, catalog_by_sku, brand}`.
   `search_catalog` y `show_product_card` se cierran sobre ese `store` (closures dentro del turno);
   `TOOL_FUNCS` se arma por request. **`SYSTEM_STORE` se construye con el mismo f-string de hoy** para
   que los bytes sean estables entre requests del mismo store — de eso depende el cache.
3. `load_store(store_id)` en `db.py`, con caché en proceso de 60s.
   *ponytail: TTL en vez de invalidación explícita — funciona igual con varias instancias de Railway.*
4. Rutas públicas resueltas por **host + path** (ver "Esquema de URLs" arriba): el `Host` da el tenant
   (subdominio = `tenants.slug`), el path da la sucursal (`stores.qr_token`). Path vacío = From Home.
   `POST /chat` y `GET /public/config` leen los dos. `/api/*` sigue usando el uuid.
   404 si el store no existe o su tenant está `suspendido`.
5. `web/index.html` → `dashboard/public/chat.html`: `BRAND` deja de ser constante, sale de
   `GET /public/config` con el token leído de `?t=`. `applyBrand()` (líneas 236-253) no cambia.
   El `session_id` de `localStorage` queda aislado solo: cada tenant es su propio origen.
   Rewrite en `next.config`: `/:token` → `/chat.html?t=:token`.
6. **Instrumentar `events` aquí, no en M7**: un INSERT `kind='user_message'` al entrar el turno y uno
   `kind='search'` dentro de `_run_tools` cuando el tool es `search_catalog` (con `results_count` y
   `skus`). Son ~8 líneas y hacen que M7 llegue con datos históricos en vez de una tabla vacía.
7. CORS: cerrar `allow_origins` al dominio de Vercel (hoy `["*"]`, `server.py:493`).
8. **Actualizar `hardware/CLAUDE.md`**: la regla de espejo con `main.ipynb` ahora apunta a `agent.py`;
   completar la sección "Comandos de desarrollo" que está vacía.
9. **Concurrencia: ya viene resuelta de MC** — este módulo hereda el loop async, el lock por sesión y
   el chain de errores. Lo único que M2 agrega encima:
   - `Session` gana `store_id`; el barrido y el lock no cambian.
   - Las escrituras a `events` (punto 6) van con `psycopg.AsyncConnection` o `to_thread` — no bloquear
     el event loop con I/O de DB dentro del turno.
   - **Preservar la invariante de MC.3** al portar el loop: un turno que falla no deja historial parcial.
     `test_error_no_corrompe_historial` es lo que lo detecta.
   - **No** construir pre-warming de caché: hoy sería un no-op (prefijo < 4096 tokens en Haiku 4.5).

**No construir:** subida de CSV (M3) ni edición de branding (M5) — el catálogo de la tienda de prueba se
carga con un script de seed que lee `catalog.csv`.
**Aceptación:** `python tests.py` pasa (cubre el orden de tools y las 4 salidas del loop). Dos stores con
catálogos distintos responden distinto en el mismo backend. **Prueba de concurrencia:** 20 sesiones
simultáneas contra el mismo `store_id` terminan las 20 con historiales correctos y separados; y dos
requests con el MISMO `session_id` disparados a la vez se serializan en vez de corromper la sesión
(este último se puede cubrir en `tests.py` con un `chat` falso, sin gastar un token).

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local:

- **`hardware/agent.py`** (NUEVO) — el cerebro salió de `server.py`: `SYSTEM_GENERIC` (intacto),
  `build_system_store(store)` / `make_greeting(store)`, los 4 schemas, `calculate`,
  `search_catalog(store, …)` / `show_product_card(store, …)`, `tool_funcs(store)` (closures por
  request), `_run_tools` (ahora devuelve también `busquedas` para `events`), `_una_llamada(messages, store)`
  y `responder_stream(historial, texto, store, log_event=None)`. `client`, `API_SEM`, `MAX_TURNS`
  se mudaron aquí. `load_catalog` + `HEADER_ALIASES` también (los usa el seed y el notebook).
- **`server.py`** quedó solo con transporte: CORS por `ALLOWED_ORIGINS` (default `*`), `lifespan`,
  `/api/me`, router de M1, `Session` (gana `store_id`), `get_session(id, store)`,
  `procesar_turno(id, msg, store, log_event)`, `_event_logger()` (INSERT async a `events`, tragándose
  errores), y `POST /chat` + `GET /public/config` resueltos por `token`.
- **`db.py`** — `load_store_by_token(qr_token)` con caché en proceso de 60s (`STORE_TTL`), JOIN a
  `tenants` (404 si `status != 'activo'`), `price` casteado a float para igualar al catálogo del CSV.
  `Store` se importa de `agent.py`.
- **Instrumentación de `events`** (punto 6): `responder_stream` llama `log_event("user_message", …)` al
  entrar y `log_event("search", results_count=…, skus=…)` por cada `search_catalog`. `agent.py` no
  toca la DB — junta las búsquedas y `server.py` las escribe.
- **Ruteo por token** en vez de host+path: el `qr_token` es UNIQUE y hay uno por sucursal, así que
  basta. El subdominio (tenant) solo hace falta para *From Home* (raíz sin token), que sigue diferido
  y lo resolverá el middleware de Vercel — no este backend.
- **`dashboard/public/chat.html`** (movido de `hardware/web/index.html`, ya borrado): `BRAND` sale de
  `GET /public/config?t=<token>`; token leído de `?t=`; `POST /chat` lleva `token` en el body;
  `applyBrand()` sin cambios. Token inválido → mensaje de error, input deshabilitado.
  `next.config.mjs`: rewrite `/:token([a-z2-7]{8,})` → `/chat.html?t=:token`.
- **`hardware/seed_store.py`** (NUEVO) — siembra "Ferretería Chiconcuac" + sucursal con el `store_map`
  real + catálogo desde `catalog.csv`. `python seed_store.py <slug> <csv>` para una 2a tienda.
- `tests.py`: MC tests adaptados a la nueva firma (`store`, patch de `agent._una_llamada`), + 2 nuevos
  — `test_dos_stores_responden_de_su_propio_catalogo` (aceptación de M2) y `test_eventos_se_registran`.
  `python tests.py` verde.
- **`hardware/CLAUDE.md`**: la regla de espejo ahora es `main.ipynb` ↔ `agent.py`; "Comandos de
  desarrollo" llenado.

Sin correr todavía: el front (`npm install` sigue pendiente, Node 18 en la máquina). El `API_URL` de
`chat.html` está hardcodeado a `localhost:8000` con nota de cambiarlo al backend de Railway al deployar
(un `.html` estático no lee env de Next).

---

### M3 — Catálogo: subir CSV + estado (req. 5)
**Depende de:** M2. **Nivel:** admin.

#### Cómo entra un CSV a la base

**El archivo CSV nunca se guarda.** Se lee, se convierte en filas, y se tira. Lo que queda en la base
son los productos, no el archivo:

```
catalogo.csv  (lo que sube el cliente)
  Código,Nombre,Categoría,Marca,Precio,Existencia,Imagen
  PT-2001,Pintura exterior impermeable 1gal,Pintura,ComexPro,28.50,34,https://...
        │
        │  parse_catalog() traduce los headers con HEADER_ALIASES
        │  (Código→sku, Existencia→stock, …) — ya existe en server.py:147-159
        ▼
tabla catalog_items  (una fila por producto, por tienda)
  store_id                              sku      name                    price  stock
  a1b2…-tienda-centro                   PT-2001  Pintura exterior…       28.50     34
```

Un CSV de 500 productos son 500 `INSERT`. Volver a subir el catálogo es `DELETE` de las filas de esa
tienda + `INSERT` de las nuevas, en una transacción: o entra completo o no entra nada.

**`catalog_source` no guarda el CSV** — es solo una etiqueta de texto (`'csv'` o `'api'`) que dice *de
dónde vino* este catálogo, para que la pantalla muestre "Subido por CSV hace 2 días" en vez de
"Sincronizado por API hace 10 minutos". Nada más.

**En Railway:** un plugin de Postgres en el proyecto, que da el `DATABASE_URL`; las filas viven ahí y
Railway se encarga del disco y los respaldos. **No se guarda el CSV en el disco del contenedor** — el
filesystem de Railway es efímero y se borra en cada redeploy, así que un archivo ahí desaparecería solo.
Ésa es la razón concreta de que el catálogo viva en Postgres y no como archivo.

Para el chat, el catálogo se sigue leyendo **desde memoria** como hoy (`CLAUDE.md:43-49`): `load_store()`
lo trae de Postgres una vez y lo cachea 60s, así que `search_catalog` no toca la base en cada pregunta.
Postgres es dónde vive, no dónde se busca.

- Refactorizar `load_catalog(path)` → `parse_catalog(fileobj)`: misma tabla `HEADER_ALIASES`
  (`server.py:147-159`), mismo casteo de `price`/`stock`, pero **devuelve `(rows, warnings)` en vez de
  `print`** — los warnings son lo que la UI enseña ("ninguna columna se mapeó a `precio`").
  `load_catalog(path)` se queda como wrapper de una línea para el notebook y `tests.py`.
- `POST /api/stores/{id}/catalog` (multipart): parsea → si hay error, 400 con los warnings y **no toca la
  DB** → si no, `DELETE + INSERT` de `catalog_items` en una transacción, `catalog_updated_at = now()`.
- `GET /api/stores/{id}/catalog/status` → `{items, updated_at, source, warnings, sample: [5 filas]}`.
- Pantalla `/admin/catalogo`: drop zone, preview de las primeras filas ANTES de confirmar, warnings en
  amarillo, y la tarjeta "Última actualización: hace X" por tienda.
- Para `catalog_source='api'`: la tarjeta muestra el estado y la última sincronización. **Hoy no hay
  ninguna integración API** — se muestra como "no configurado", no se inventa un conector.

**No construir:** conectores a POS, sincronización programada, edición fila por fila.
**Aceptación:** subir `hardware/catalog.csv` (headers en español: `Código,Nombre,Categoría,...`) carga los
productos y el chat de esa tienda los encuentra. Un CSV con headers desconocidos avisa y no borra el catálogo previo.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (subida real de `catalog.csv` +
CSV de headers basura que devuelve 400 sin borrar los 8 productos previos):

- **`agent.py`** — `load_catalog(path)` se partió en **`parse_catalog(fileobj)`**
  (devuelve `(rows, warnings)`, sin `print`) + wrapper de disco de 4 líneas que
  sigue imprimiendo, para notebook / `seed_store.py` / `tests.py`. `FIELD_LABELS`
  traduce los nombres canónicos a español en los warnings. `HEADER_ALIASES` y el
  casteo `price`/`stock` intactos. El notebook **no** cambia (`parse_catalog` es
  plomería de servidor, como `log_event`).
- **`catalog_routes.py`** (NUEVO) — `APIRouter(prefix="/api/stores")`, todo bajo
  `current_user`. `_owned_store()` valida la tienda contra el `tenant_id` del
  usuario (superadmin pasa a cualquiera). Rutas:
  - `GET /api/stores` — tiendas que el usuario administra + `item_count`,
    `catalog_source`, `catalog_updated_at`. Alimenta `/admin/catalogo`.
  - `POST /api/stores/{id}/catalog` — **body = CSV crudo (`text/csv`), sin
    multipart** (ponytail: un solo archivo, así `python-multipart` no entra como
    dep). `?dry_run=true` → preview + warnings sin tocar la DB. `_normalize()`
    convierte `price`/`stock` no numéricos a NULL + warning, dedup de SKU
    last-wins, y marca error (→ 400, DB intacta) si no hay filas o ninguna trae
    SKU. `_decode_csv` prueba `utf-8-sig` y `cp1252` (Excel MX).
  - `GET /api/stores/{id}/catalog/status` → `{items, updated_at, source, warnings,
    sample: [5]}`.
- **`db.py`** — `replace_catalog(store_id, rows, warnings)`: `DELETE + INSERT` de
  `catalog_items` + `UPDATE stores` en **una transacción**. Importa
  `CANONICAL_FIELDS` de `agent`.
- **`schema/002_catalog_warnings.sql`** — `stores.catalog_warnings jsonb DEFAULT '[]'`,
  para que `/catalog/status` devuelva los warnings de la última subida.
- **`server.py`** — `include_router(catalog_routes.router)`.
- **`tests.py`** — `test_parse_catalog_reporta_warnings` (nuevo, sin DB). El
  self-check offline de `catalog_routes.py` (`python catalog_routes.py`) cubre
  parseo + normalización + el caso "headers desconocidos → error, no filas".
  `python tests.py` verde.
- **`dashboard/`** — `lib/api.ts` gana `apiUpload` (no lanza en 4xx, así el 400
  llega con sus warnings). `app/admin/catalogo/page.tsx` (tarjeta por tienda +
  estado; `catalog_source='api'` → "no configurado"), `upload-form.tsx` (client:
  drop zone → `previewCatalog` (dry-run) → tabla de muestra + warnings amarillos +
  errores rojos → botón "Confirmar y reemplazar"), `actions.ts` (server actions
  que reenvían el `File` como bytes al backend). Estilos inline como el resto.
  **Front sin correr** — `npm install` sigue pendiente (Node 18), igual que M0–M2.

---

### M4 — Generador de QRs (req. 2 y 7)
**Depende de:** M1. **Paralelizable con M3/M5.** **Nivel:** superadmin, 100%.

Los requisitos 2 y 7 son el mismo módulo. **El QR es por TIENDA, no por tenant**, y apunta al chat de
*esa* tienda — un tenant con 4 sucursales tiene 4 QRs distintos, cada uno abriendo su propio catálogo,
su propio `store_map` y su propia analítica. Es la regla que no se puede confundir en este módulo.

El QR **no se guarda en ningún lado**: su contenido sale de `stores.qr_token`
(`https://{tenant}.altavision.ai/{token}`), así que "se genera una vez que se introduce el tenant" ya es cierto sin hacer nada — existe desde el
instante en que existe la tienda. Nada de tabla `qr_codes` ni de blob storage.

**El admin (retailer) no ve QRs.** Si pierde un impreso, lo pide por el botón de soporte (M8) y
altavision se lo manda. Decisión explícita del usuario.

#### Qué entrega el módulo

La salida de M4 **alimenta un paso manual posterior**: el operador de altavision descarga los assets y
se los pasa a Claude Design, que compone el cartel de pasillo. Por eso M4 **no** diseña la pieza impresa
— solo produce material limpio. Pantalla `/superadmin/qr`, por tienda:

| Asset | Formato | Por qué así |
|---|---|---|
| QR | **SVG** (principal) + PNG | El SVG es vectorial: escala a un cartel tamaño carta sin pixelearse. El PNG es el fallback para pegar rápido |
| Logo del tenant | link de descarga a `brand_logo_url` | Claude Design lo necesita para componer el cartel |
| Colores | `brand_accent` / `brand_navbar_bg` en hex, con click-to-copy | Lo mismo, y evita que alguien los saque a ojo de una captura |
| URL en texto | — | **No se imprime.** El token es opaco a propósito (ver "Esquema de URLs"): una URL legible en el cartel reabre justo lo que el token cierra |

#### Cómo se generan

No se "generan" y se guardan: el contenido del QR es función pura del `qr_token`, así que se dibuja en
el browser cuando alguien abre la pantalla. Librería `qrcode` (npm, **v1.5.4, MIT** — verificado), que
corre del lado del cliente:

```js
import QRCode from "qrcode";

const url = `https://${tenant.slug}.altavision.ai/${store.qr_token}`;

// SVG — el entregable principal, el que va a Claude Design
const svg = await QRCode.toString(url, {
  type: "svg", errorCorrectionLevel: "H", margin: 2,
  color: { dark: "#000000", light: "#ffffff" },
});

// PNG — respaldo. width explícito: el default (~200px) se ve pixeleado impreso
const png = await QRCode.toDataURL(url, { errorCorrectionLevel: "H", margin: 2, width: 2048 });
```

La descarga es un `Blob` + `<a download>`, sin librería extra. Tres detalles que no son obvios:

- **Corrección `H`** porque el cartel se ensucia, se despega y se raya en una ferretería. **`margin: 2`**
  porque un QR sin quiet zone simplemente no escanea.
- **`width: 2048` en el PNG.** El default de `toDataURL` son ~200px: se ve bien en pantalla y pixeleado
  en un cartel. Es el error clásico de este módulo.
- **Negro sobre blanco, no en colores de marca.** El SVG sale en vector puro y Claude Design lo recolorea
  si quiere; generarlo ya teñido solo le quita contraste.

**Validar el dominio antes de permitir la descarga.** El footgun real de M4 es imprimir 50 carteles
apuntando a `localhost:3000` o a una preview de Vercel. Si la base no es el dominio de producción, la
pantalla bloquea la descarga. Es una condición; la alternativa es papel a la basura.

Se eligió `qrcode` sobre `qrcode.react` porque el entregable es un **archivo descargable**: `toString`
devuelve el SVG como string, listo para `Blob`. `qrcode.react` renderiza elementos React y habría que
serializar el DOM con un ref para bajarlo.

#### ¿Y si se pierde la imagen del QR?

Se vuelve a bajar y **sale idéntica**. El QR es una función pura de dos datos que viven en la base
(`tenants.slug` + `stores.qr_token`): mismo token, mismos módulos, mismo código escaneable. No hay
archivo que respaldar, y por eso no hay blob storage ni tabla `qr_codes` — no existe nada que perder.

La única forma de que un QR cambie es **rotar el token a propósito**. Ahí sí el anterior deja de
funcionar para siempre, que es exactamente lo que se busca cuando se rota.

*Detalle menor:* si en el futuro se actualiza la librería `qrcode`, el markup del SVG podría cambiar
cosméticamente, pero los módulos del código —lo que la cámara lee— son los mismos. Un cartel viejo y
uno reimpreso siguen llevando al mismo lugar.

#### Cuánto cuesta

**$0 en software.** `qrcode` es MIT y corre en el browser: no hay servicio de terceros, no hay costo por
QR, no hay endpoint que escale, y como no se guarda ninguna imagen tampoco hay costo de storage.

Lo que **no** hace falta contratar: los servicios de "QR dinámico" (QR Code Generator, Bitly y
similares) cobran $10-40 USD al mes por código con tracking. No aplican aquí — nuestro QR ya es dinámico
en el sentido que importa (el token apunta a una fila que nosotros controlamos: se puede cambiar
branding, catálogo, o rotar el token), y el tracking es la tabla `events` que ya está en el plan.

El único costo real es **imprimir el cartel**, que es papel y tinta: una hoja tamaño carta a color en
una impresora de oficina, o unos pesos en una copiadora.
- **QR limpio, sin logo encima.** En la versión anterior de este plan el logo iba centrado sobre el QR;
  ya no: Claude Design coloca el logo al componer la pieza, y superponerlo aquí solo le quita capacidad
  de lectura al código. Menos código y mejor resultado.
- Los colores y el logo vienen de M5. **M4 no depende de M5**: si todavía no existe, la pantalla muestra
  el QR y la URL, y los valores de marca se llenan a mano. No bloquea.

#### `qr_token` por sucursal (cambio de schema)

`stores.qr_token text UNIQUE NOT NULL` — 8-10 chars base32, generado al crear la sucursal (M1). **Uno
por sucursal, nunca compartido**: es lo que hace que dos QRs del mismo cliente abran catálogos distintos.

El razonamiento (por qué opaco y no legible) está en **"Esquema de URLs"** arriba. Aquí el efecto
práctico: `POST /api/admin/stores/{id}/rotate-token` lo regenera, se reimprime ese cartel y el link
viejo muere. El `slug` legible vive en `tenants`, no aquí — ése sí se comparte a propósito.

**No construir:** endpoint de QR en el backend (se genera en el browser), tabla `qr_codes`, storage de
imágenes, hoja de impresión con `window.print()` (la pieza la hace Claude Design), QRs con tracking de
campaña, QR por pasillo. *ponytail: un zip con QR+logo+colores es tentador y son 3 descargas sueltas —
agregarlo solo si el operador se queja de bajarlas una por una.*

**Aceptación:** crear un tenant con 2 tiendas → bajar los 2 SVG → escanear cada uno con un teléfono abre
**chats distintos**, cada uno con el catálogo y el nombre de SU tienda. Abrir el SVG en un editor
vectorial y escalarlo a tamaño carta se ve nítido.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (`GET /api/admin/stores`, rotate,
404 en id inexistente):

- **`hardware/admin_routes.py`** — dos endpoints nuevos bajo `require_superadmin`:
  - `GET /api/admin/stores` — lista plana de TODAS las sucursales + `tenant_name`,
    `tenant_slug`, `brand_logo_url`, `brand_accent`, `brand_navbar_bg`. Es lo único
    que consume `/superadmin/qr`; no hay endpoint que "genere" ni guarde el QR.
  - `POST /api/admin/stores/{sid}/rotate-token` — `UPDATE stores SET qr_token`
    (mismo `_qr_token()` de M1, 8 chars base32), 404 si no existe. El caché de
    `load_store_by_token` (TTL 60s) recoge el token nuevo solo.
  - Self-check offline (`python admin_routes.py`) sin cambios — cubre la forma del
    token. `tests.py` no toca el cerebro, sigue verde.
- **`dashboard/`**:
  - `app/superadmin/qr/page.tsx` (server) — fetch `GET /api/admin/stores`, lista de tarjetas.
  - `app/superadmin/qr/qr-card.tsx` (client) — `qrcode` v1.5.4: preview SVG inline,
    descarga SVG (`Blob`) + PNG (`toDataURL` width 2048), `errorCorrectionLevel:'H'`,
    `margin:2`, negro sobre blanco. Colores con click-to-copy, link de descarga al
    logo, botón "Rotar token" (`confirm()` → server action `rotateToken`).
  - **Gate de dominio:** la descarga solo se habilita si
    `NEXT_PUBLIC_QR_BASE_DOMAIN === 'altavision.ai'` (se setea solo en Vercel prod).
    En dev/preview la pantalla muestra el QR y la URL pero bloquea la baja — evita
    imprimir carteles apuntando a `localhost` o a una preview.
  - `app/superadmin/actions.ts` gana `rotateToken(sid)`; `app/superadmin/page.tsx`
    enlaza a `/superadmin/qr`. `package.json`: `qrcode@1.5.4` + `@types/qrcode`.
  - **Front sin correr** — `npm install` sigue pendiente (Node 18 en la máquina),
    igual que M0–M3.

Setup en Vercel (producción): agregar env `NEXT_PUBLIC_QR_BASE_DOMAIN=altavision.ai`.
Sin eso, `/superadmin/qr` funciona pero no deja descargar.

---

### M5 — Branding: logo y color (req. 1)
**Depende de:** M2. **Nivel:** admin (por tenant).

- `GET/PUT /api/branding` → los 4 campos `brand_*` de `tenants`. Validar el color como hex `#rrggbb`
  (viaja a un CSS custom property; un string libre ahí es inyección de CSS).
- Logo: `POST /api/branding/logo` → Vercel Blob, guarda la URL. Validar content-type y tamaño (≤512KB).
- Pantalla `/admin/marca`: color pickers + upload, y **un preview en vivo del chat** — un `<iframe>` de
  `/{qr_token}` recargado al guardar. Reusa `applyBrand()` que ya existe, no se reimplementa.

**No construir:** temas, dark mode, fuentes por cliente, CSS libre. Son los 4 valores que `applyBrand()`
ya sabe aplicar (`index.html:236-253`), ni uno más.
**Aceptación:** cambiar el acento a rojo y guardar → el chat de todas las tiendas del tenant abre en rojo
en <60s (TTL del caché de M2).

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (`GET/PUT /api/branding`, colores
inválidos, 403 de superadmin, dos sucursales del mismo tenant reflejando el mismo
cambio de color vía `/public/config`):

- **`hardware/branding_routes.py`** (NUEVO) — `APIRouter(prefix="/api/branding")`
  bajo `current_user` (nivel admin, no superadmin): `_require_tenant()` rechaza con
  403 a un usuario sin `tenant_id` (un superadmin no tiene tenant propio, este
  módulo no le presta el de nadie). `GET` devuelve los 4 `brand_*` de `tenants` +
  la lista de sucursales del tenant (`id, name, qr_token`) — solo para que el
  preview arme el `iframe` sin un segundo endpoint. `PUT` acepta los 3 colores
  (`brand_accent`, `brand_navbar_bg`, `brand_navbar_text`), validados con
  `field_validator` contra `^#[0-9a-fA-F]{6}$` (422 si no matchea), y hace
  `UPDATE` solo de los campos que llegaron (`exclude_unset`). `POST /logo` — body
  = imagen cruda (mismo patrón sin-multipart de `catalog_routes.py`), valida
  `Content-Type` contra png/jpeg/webp/svg y tamaño ≤512KB, sube a Vercel Blob por
  su API REST directa (`PUT https://blob.vercel-storage.com/branding/{tenant_id}.{ext}`,
  `Authorization: Bearer BLOB_READ_WRITE_TOKEN`, `x-add-random-suffix: 0` para
  pisar la misma URL en cada reemplazo) y guarda la URL devuelta en
  `tenants.brand_logo_url`. Sin `BLOB_READ_WRITE_TOKEN` en el entorno, responde 500
  con mensaje claro en vez de fallar oscuro — así se probó en local.
  **Ojo:** esa llamada REST replica el contrato del SDK oficial de `@vercel/blob`
  de memoria (no hay SDK de Python ni doc pública de la API REST cruda que haya
  podido confirmar en vivo); no se pudo probar de punta a punta contra un
  `BLOB_READ_WRITE_TOKEN` real. Antes de confiar en producción, correr una subida
  real y ajustar si el shape de la respuesta (`.json()["url"]`) no coincide.
  `brand_logo_url` **no** se acepta por `PUT` a propósito — solo entra validado
  por `/logo`, para no aceptar una URL de imagen arbitraria sin pasar por
  content-type/tamaño. Schema sin cambios: los 4 campos ya existían desde
  `001_init.sql` (M0). Self-check offline en `python branding_routes.py`.
- **`server.py`** — `import branding_routes` + `app.include_router(branding_routes.router)`
  (`# M5: logo y color por tenant bajo /api/branding`). `tests.py` sigue verde
  (no toca el cerebro).
- **`dashboard/`** — `lib/api.ts` gana `apiPut` (mismo contrato que `apiPost`,
  verbo distinto) y `apiUpload` gana un tercer parámetro `contentType` (default
  `text/csv`, no rompe las llamadas de M3). `app/admin/marca/page.tsx` (server,
  `GET /api/branding`), `branding-form.tsx` (client: `input type=color` nativo +
  hex a mano — sin librería de picker — para los 3 colores, `input type=file`
  para el logo, botón "Recargar preview" que remonta un `<iframe src="/{qr_token}">`
  de la primera sucursal del tenant — reusa `applyBrand()` de `chat.html` tal
  cual, sin tocarlo), `actions.ts` (server actions → `apiPut` / `apiUpload` +
  `revalidatePath`). `app/admin/page.tsx` gana el link a `/admin/marca` (mismo
  patrón que el link a `/admin/catalogo` de M3). Estilos inline como el resto —
  M10 es quien estila. **Front sin correr de punta a punta** (`npm install`
  pendiente, Node 18 en la máquina), pero `npx tsc --noEmit` sí corre con el
  `node_modules` existente: los 3 archivos nuevos de M5 compilan sin error (los
  2 errores que sí reporta `tsc` son preexistentes de M3/M4 — `qrcode` sin
  instalar y un `status` duplicado en `catalogo/actions.ts` — no se tocaron, no
  son de este módulo).

Prueba manual del backend (con `DEV_AUTH_BYPASS`, contra el tenant "Ferretería
Chiconcuac" con 2 sucursales):

```bash
cd hardware && DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --port 8011
AD='-H X-Dev-Email:admin@chiconcuac.com'   # admin del tenant, no superadmin
curl -s $AD localhost:8011/api/branding                      # -> defaults + stores[]
curl -s $AD -H content-type:application/json -XPUT localhost:8011/api/branding \
  -d '{"brand_accent":"#e21f26"}'
curl -s "localhost:8011/public/config?t=<qr_token_sucursal_1>" | python3 -m json.tool  # accent rojo
curl -s "localhost:8011/public/config?t=<qr_token_sucursal_2>" | python3 -m json.tool  # accent rojo también
curl -s -o /dev/null -w '%{http_code}\n' $AD -H content-type:application/json -XPUT \
  localhost:8011/api/branding -d '{"brand_accent":"rojo"}'    # -> 422
curl -s -o /dev/null -w '%{http_code}\n' -H X-Dev-Email:alexmova13@gmail.com \
  localhost:8011/api/branding                                 # -> 403 (superadmin sin tenant)
```

Setup en Vercel/Railway (producción): `BLOB_READ_WRITE_TOKEN` en las env del
backend (Railway, no del dashboard — la subida de logo la hace el FastAPI, no
Next). Sin él, `/admin/marca` funciona para colores pero la subida de logo
responde 500 con el mensaje explícito.

---

### M6 — Planes y gating (req. 4)
**Depende de:** M1. **Nivel:** superadmin cambia, admin solo ve.

- `plans.py` con un dict `PLAN_FEATURES` como **única** fuente de verdad; se expone en `/api/me.features`.
- Backend **enforcea** (403 si la feature no está en el plan); el frontend solo esconde. Ocultar sin
  enforcear no es gating, es decoración.
- `PUT /api/admin/tenants/{id}/plan` (superadmin). El admin ve su plan y un botón "Contactar ventas".

**Tabla confirmada** (CLAUDE.md pide preguntar el plan de cada feature nueva — ya se preguntó):

| | esencial | pro | escala |
|---|---|---|---|
| Tiendas | 1 | 5 | ilimitadas |
| Chat + branding | ✓ | ✓ | ✓ |
| Catálogo CSV | ✓ | ✓ | ✓ |
| Analítica: top búsquedas, horas | ✓ | ✓ | ✓ |
| Analítica: zero-results, export | — | ✓ | ✓ |
| Comparativa entre tiendas | — | — | ✓ |
| Catálogo por API | — | — | ✓ |
| Usuarios admin por tenant | 1 | 3 | ilimitados |

El **QR no aparece en esta tabla**: es superadmin (M4), no una feature que el admin consuma, así que no se gatea por plan.

#### Conteo de conversaciones por tienda/mes

Los planes no se diferencian solo por features: también por **volumen de conversaciones al mes**. Y para
una parte grande del mercado —la ferretería independiente de una sola tienda— ése es probablemente el
*único* eje que importa: las features de los planes altos (comparativa entre tiendas, ruteo entre
sucursales) no le aplican a quien tiene una sucursal, así que si sube de plan será por volumen, no por
funcionalidad. Sin este contador no hay forma de saber a quién llamarle.

- **No hay tabla nueva.** Sale de `events` (M2): `count(DISTINCT session_id)` por `store_id` y mes.
  Una conversación = una sesión, que es la misma unidad que ya usa la tarjeta de Volumen de M7.
- `PLAN_LIMITS` en `plans.py`, junto a `PLAN_FEATURES` — mismo archivo, misma fuente de verdad.
- `GET /api/usage` → por tienda: `{mes, conversaciones, limite, pct}`.
- **Admin**: tarjeta con el consumo del mes contra su límite.
- **Superadmin**: columna en la tabla de tenants y un badge cuando alguien pasa del 80% — que es la
  señal de venta, no una alarma de sistema.

**Se cuenta y se muestra; no se corta.** Nadie se queda sin asistente por un sábado bueno: rebasar el
límite es una conversación comercial, no un 403. Decisión explícita del usuario.

**Límites confirmados** (mismos que `AV-Landing`, `AsistentePrecios.jsx`): 500 / 1,500 / 3,000
conversaciones al mes para esencial / pro / escala, por tienda. `PLAN_LIMITS = {"esencial": 500, "pro": 1500, "escala": 3000}`.

**No construir:** checkout, prorrateo, webhooks, trials, corte de servicio por cuota. Decisión tomada: sin Stripe.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (gating de tiendas/usuarios, cambio
de plan, `/api/usage` con datos reales de `events`):

- **`hardware/plans.py`** (NUEVO) — `PLAN_FEATURES` (dict por plan con los 8 campos
  de la tabla confirmada: `max_stores`, `max_admin_users`, `branding`,
  `catalog_csv`, `analytics_basic`, `analytics_advanced`, `cross_store_compare`,
  `catalog_api`) y `PLAN_LIMITS` (500/1500/3000, conversaciones/tienda/mes) —
  única fuente de verdad, todo lo demás lee de aquí. `features_for(plan)` (lista
  de features en ON, la que expone `/api/me`) y `limits_for(plan)`. Self-check
  offline en `python plans.py`.
- **`hardware/admin_routes.py`** — `PLANS = set(plans.PLAN_FEATURES)` (ya no
  duplicado a mano). Gating real, no decorativo:
  - `POST /tenants/{tid}/stores` — 403 si el tenant ya tiene `max_stores` tiendas
    para su plan (`esencial`=1, `pro`=5, `escala`=ilimitadas).
  - `POST /users` (rol `admin`) — 403 si el tenant ya tiene `max_admin_users`
    admins para su plan (1/3/ilimitados). No aplica a `superadmin` (sin tenant).
  - `PUT /tenants/{tid}/plan` (NUEVO, superadmin) — cambia `tenants.plan`; 422 si
    el plan no es uno de los tres válidos.
- **`hardware/usage_routes.py`** (NUEVO) — `APIRouter(prefix="/api/usage")`,
  bajo `current_user` (no `require_superadmin`: lo usan admin y superadmin, por
  eso es un router aparte de `admin_routes.py`). `GET /api/usage` agrega
  `events` (`kind='user_message'`, `date_trunc('month', now())`) por
  `session_id` distinto = conversaciones del mes, por tienda, contra
  `plans.PLAN_LIMITS[tenant.plan]` → `{store_id, store_name, tenant_id,
  tenant_name, plan, mes, conversaciones, limite, pct}`. Admin: solo las tiendas
  de su tenant (regla de frontera — sale de `user["tenant_id"]`, nunca del
  request). Superadmin: todas. Nunca da 403 por cuota — se cuenta y se muestra,
  no se corta (decisión tomada). Self-check offline en `python usage_routes.py`.
- **`server.py`** — `import plans` + `import usage_routes`,
  `include_router(usage_routes.router)` (`# M6: consumo de conversaciones bajo
  /api/usage`). `GET /api/me` ya no regresa `features: []` fijo — usa
  `plans.features_for(plan)` (superadmin sin tenant sigue viendo `[]`, no
  cambió el contrato de M0). `tests.py` sigue verde (no toca el cerebro).
- **`dashboard/`** — `app/superadmin/actions.ts` gana `updatePlan(tid,
  formData)` (`apiPut`). `app/superadmin/[tid]/page.tsx` gana un `<select>` +
  botón "Guardar plan" (solo superadmin llega a esta pantalla). `app/superadmin
  /page.tsx` agrega columna "Uso del mes" a la tabla de tenants: trae `GET
  /api/usage`, toma el `pct` más alto entre las tiendas de cada tenant y pinta
  un badge "cerca del límite" si algún `pct >= 80` — la señal de venta, no una
  alarma de sistema (tal como pide el plan). `app/admin/page.tsx` deja de ser
  solo el JSON de `/api/me`: muestra plan + features activas, un botón
  "Contactar ventas" (`mailto:`, sin construir un flujo de soporte — eso es M8)
  y una tarjeta con el consumo del mes de cada tienda del tenant contra su
  límite (`GET /api/usage`). El JSON crudo de `/api/me` queda en un
  `<details>` colapsado en vez de desaparecer. Estilos inline como el resto —
  M10 es quien estila. **Front sin correr de punta a punta** (`npm install`
  pendiente, Node 18 en la máquina), pero `npx tsc --noEmit` corre con el
  `node_modules` existente: los archivos nuevos/editados de M6 compilan sin
  error — los 3 errores que sí reporta `tsc` son preexistentes de M3/M4 (`qrcode`
  sin instalar, un `status` duplicado), no se tocaron.

Prueba manual del backend (con `DEV_AUTH_BYPASS`), tenant nuevo en plan
`esencial` (límites 1 tienda / 1 admin):

```bash
cd hardware && DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --port 8020
SA='-H X-Dev-Email:alexmova13@gmail.com'
TID=$(curl -s $SA -H content-type:application/json -XPOST localhost:8020/api/admin/tenants \
  -d '{"name":"M6 Test Co","slug":"m6test"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -o /dev/null -w '%{http_code}\n' $SA -H content-type:application/json -XPOST \
  localhost:8020/api/admin/tenants/$TID/stores -d '{"name":"Sucursal 1"}'        # -> 201
curl -s -o /dev/null -w '%{http_code}\n' $SA -H content-type:application/json -XPOST \
  localhost:8020/api/admin/tenants/$TID/stores -d '{"name":"Sucursal 2"}'        # -> 403 (límite del plan)
curl -s $SA -H content-type:application/json -XPUT localhost:8020/api/admin/tenants/$TID/plan -d '{"plan":"pro"}'
curl -s -o /dev/null -w '%{http_code}\n' $SA -H content-type:application/json -XPOST \
  localhost:8020/api/admin/tenants/$TID/stores -d '{"name":"Sucursal 2"}'        # -> 201 (ya en pro)
curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Dev-Email: nadie@m6test.com' -H content-type:application/json \
  -XPUT localhost:8020/api/admin/tenants/$TID/plan -d '{"plan":"escala"}'        # -> 403 (no es superadmin)
curl -s $SA localhost:8020/api/usage | python3 -m json.tool                      # conversaciones/mes por tienda
```

Verificado también con datos reales: 405 sesiones insertadas en `events` para una
tienda con límite 500 → `/api/usage` regresó `pct: 81.0`, que en `/superadmin`
dispara el badge "cerca del límite" (umbral ≥80%).

**Duda/decisión de alcance a señalar:** el plan no escribió una línea
"**Aceptación:**" explícita para M6 (sí la tiene MC/M0/M1/M2/M3/M4/M5). Se
verificó contra la lista de bullets de la sección + la tabla confirmada, punto
por punto, en vez de una única línea de aceptación. El gating de "Backend
enforcea" se implementó donde hay endpoint real que gatear hoy: límite de
tiendas y de usuarios admin (M1). `analytics_advanced`, `cross_store_compare` y
`catalog_api` quedan expuestas en `/api/me.features` y en `PLAN_FEATURES` (listas
para que M7/M9 las consulten cuando existan sus endpoints), pero no hay nada que
enforcear todavía porque esas pantallas/rutas no están construidas — construirlas
sería adelantar M7/M9, que este encargo pide no tocar.

---

### M7 — Analítica (req. 6)
**Depende de:** M2 (el logging vive ahí). **Nivel:** admin, con gating de M6.

Todo es SQL sobre `events` — sin LLM, sin job nocturno, sin costo por token.

| Tarjeta | Query | Responde |
|---|---|---|
| Top búsquedas | `GROUP BY lower(query) ORDER BY count DESC` sobre `kind='search'` | "qué están buscando" |
| **Sin resultado** | igual, filtrando `results_count = 0` | "qué te piden y NO tienes" ← el dato que más vale |
| Horas pico | `GROUP BY date_trunc('hour', ts)`, heatmap hora × día | "a qué horas" |
| Categorías | `events.skus` ⋈ `catalog_items.category` | "de qué departamento" |
| Volumen | conversaciones (`session_id` distintos) y mensajes por día | tendencia |

- `GET /api/analytics?store_id=&from=&to=` → un solo endpoint que devuelve las 5 secciones.
- Filtro por tienda y por rango; export CSV (plan pro+).
- Charts: **cargar la skill `dataviz` antes de escribir la primera línea de código de gráficas.**
- **Privacidad (LFPDPPP, CLAUDE.md):** `events.query` es texto libre escrito por un cliente y puede
  traer PII. Dos cosas obligatorias, no opcionales: (a) aviso de privacidad enlazado en `chat.html`
  antes del primer mensaje, (b) retención — un cron de Railway con
  `DELETE FROM events WHERE ts < now() - interval '180 days'`. Nunca guardar teléfono, nombre ni email
  del cliente final.

**No construir:** clasificación de intención con LLM, embeddings, clustering, funnels de conversión,
"¿compró o no?". El "por qué lo piden" de esta versión son las búsquedas sin resultado y las categorías.
*ponytail: si los agregados se quedan cortos, el upgrade es un job nocturno con Haiku etiquetando
conversaciones — decidido explícitamente como fuera de alcance hoy.*

> **Revertido en M11 (2026-09-22):** "funnels de conversión, ¿compró o no?" se decidió fuera de
> alcance aquí porque en ese momento no existía carrito ni `orders` — no había nada que "convertir".
> Con el carrito construido después de M7, ese dato ya es barato de sacar (dos `kind` nuevos en
> `events` + agregados sobre `orders`, sin LLM ni job nocturno, mismo criterio de este módulo). Ver
> M11 abajo.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (eventos de prueba insertados a mano —
40 `user_message` + búsquedas correlacionadas en varias horas/días, 2 tenants
distintos para probar aislamiento):

- **`hardware/analytics_routes.py`** (NUEVO) — `APIRouter(prefix="/api/analytics")`,
  bajo `current_user`. Un solo `GET /api/analytics?store_id=&from=&to=&format=`.
  `_store_and_features()` valida la tienda contra el tenant del usuario (mismo
  patrón que `catalog_routes._owned_store`) y saca las features del **plan del
  tenant dueño de la tienda** — nunca del usuario que mira, así un superadmin (sin
  plan propio) ve siempre todo, como pide M9 ("modo lectura" de cualquier tenant).
  Gating real (403, no decorativo): sin `analytics_basic` el endpoint entero 403;
  sin `analytics_advanced`, `zero_results` viaja como `null` (el dato nunca sale
  del backend) y `?format=csv` da 403. 5 queries SQL puras sobre `events`
  (`_sections`): top búsquedas, sin-resultado, heatmap hora×día (`extract(dow/hour
  from ts)`), categorías (`events.skus` ⋈ `catalog_items.category` vía
  `CROSS JOIN LATERAL jsonb_array_elements_text` — el `JOIN` explícito con
  `catalog_items` tiene más precedencia que la coma con `events`; sin el
  `LATERAL` explícito Postgres no resuelve la referencia, bug real encontrado y
  corregido durante la verificación), volumen por día (`session_id` distintos +
  mensajes). `?format=csv` arma un CSV con las 5 secciones (`csv` de stdlib) vía
  `Response` con `Content-Disposition: attachment`. Self-check offline en
  `python analytics_routes.py` (parseo de rango de fechas, CSV de un dataset a
  mano).
- **`hardware/retention.py`** (NUEVO) — el cron de retención que pide la nota de
  privacidad del plan: `DELETE FROM events WHERE ts < now() - EVENTS_RETENTION_DAYS
  interval` (default 180). Sync, conexión propia (como `db.migrate()`) — un cron es
  un proceso corto, no necesita el pool async del servidor. Verificado insertando un
  evento de 200 días de antigüedad: se borró exactamente ese, los demás intactos.
  No vive dentro de FastAPI a propósito — Railway ya da cron jobs de plataforma
  (ver "Setup de plataformas" abajo, sección nueva "4.").
- **`dashboard/public/privacidad.html`** (NUEVO) — aviso de privacidad LFPDPPP
  simple: qué se recibe (el texto del mensaje), para qué, cuánto se guarda (180
  días, mismo número que `retention.py`), derechos ARCO.
  **`dashboard/public/chat.html`** — franja `#privacy-notice` siempre visible arriba
  del input (nunca un modal que se salte sin leer), con el link a
  `/privacidad.html` y una línea pidiendo no escribir teléfono/correo/nombre
  completo en el chat.
- **`server.py`** — `import analytics_routes` + `include_router(analytics_routes.router)`
  (`# M7: agregados de events bajo /api/analytics`).
- **`dashboard/`** — `lib/api.ts` gana `apiGetText` (como `apiGet` pero para el CSV,
  expone el `filename` del `Content-Disposition`). `app/admin/analitica/` (NUEVO):
  `page.tsx` (server component, reusa `GET /api/stores` de M3 — "reciclar antes de
  crear", no duplica ese endpoint), `actions.ts` (`fetchAnalytics`/`exportCsv`,
  mismo patrón `"use server"` que M3/M5), `charts.tsx` (barras/heatmap en HTML+CSS
  puro, **sin librería de gráficas ni dependencia nueva** — mismo criterio que el
  resto del dashboard, M10 estila; paleta y forma siguen la skill `dataviz`: un
  hue para magnitud, dos hues categóricos fijos con leyenda cuando hay 2 series,
  valores siempre en texto, heatmap con rampa secuencial de un solo hue,
  `<title>` nativo como capa de hover mínima), `view.tsx` (client component:
  selector de tienda + rango de fechas nativo `<input type=date>`, banner de
  "disponible en plan Pro" en vez de la sección cuando falta `analytics_advanced`,
  botón de exportar que arma el CSV en un `Blob` y lo descarga). Link agregado en
  `/admin`. `npx tsc --noEmit` no reporta errores nuevos (los 3 que salen son
  preexistentes de M4/M3, no tocados). `npm run build` sigue fallando por el mismo
  motivo ya documentado en M4 (`qrcode` sin instalar, Node 18) — ajeno a M7, no se
  tocó. Verificado en `npm run dev`: `/admin/analitica` respondió 200 y el HTML
  server-rendered ya trae la tienda real (`GET /api/stores` vivo) en el `<select>`.

Prueba manual del backend (con `DEV_AUTH_BYPASS`), tenant en plan `esencial`:

```bash
cd hardware && DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --port 8030
AD='-H X-Dev-Email:admin@m7esencial.com'
curl -s $AD "localhost:8030/api/analytics?store_id=$SID" | python3 -m json.tool
#   -> analytics_advanced:false, zero_results:null, top_searches/peak_hours/categories/volume con datos
curl -s -o /dev/null -w '%{http_code}\n' $AD "localhost:8030/api/analytics?store_id=$SID&format=csv"
#   -> 403 (plan esencial no exporta)
curl -s -o /dev/null -w '%{http_code}\n' $AD "localhost:8030/api/analytics?store_id=<tienda de OTRO tenant>"
#   -> 403 (regla de frontera)
```

Subir el tenant a `pro` (`PUT /api/admin/tenants/{id}/plan`) hace aparecer
`zero_results` con datos reales y el export CSV pasa a 200 con las 5 secciones.
Un superadmin (`X-Dev-Email` del email sembrado) ve `analytics_advanced:true` y
exporta sin importar el plan del tenant que esté mirando.

**Duda/decisión de alcance a señalar:** la tabla de M6 solo gatea explícitamente
"top búsquedas, horas" (`analytics_basic`) vs. "zero-results, export"
(`analytics_advanced`); no menciona categorías ni volumen. Se trataron como parte
de `analytics_basic` (visibles en los tres planes) por ser lectura agregada sin
riesgo, dejando `analytics_advanced` únicamente para lo que la tabla nombra
explícito. Si la intención era otra, es un cambio de una palabra en
`analytics_routes.py::_sections` (mover esas dos queries detrás del flag).

---

### M8 — Soporte (req. 8)
**Depende de:** M0. **Paralelizable con todo.**

Botón flotante en el dashboard → WhatsApp (`wa.me/<numero>?text=...`) y mailto, con el nombre del tenant
y la tienda prellenados en el mensaje para saber quién escribe sin preguntarlo.

**No construir:** widget de tickets, Intercom, base de conocimiento, chatbot de soporte. Son ~15 líneas.
*ponytail: si el volumen de mensajes deja de ser manejable por WhatsApp, ahí se evalúa ticketing.*

#### Estado de la implementación (2026-08-30)

Construido, 100% frontend — M8 no toca `server.py` ni ninguna tabla:

- **`dashboard/app/admin/support-button.tsx`** (NUEVO) — dos pills fijos (WhatsApp + Correo),
  sin `"use client"` (son solo `<a href>`, no hay estado). El mensaje se arma con el tenant
  y los nombres de las tiendas del admin (`Hola, soy de <tenant> (<tiendas>). Necesito ayuda
  con...`). Sin `SUPPORT_WHATSAPP` configurado, el pill de WhatsApp no se renderiza y solo
  queda mailto — mismo patrón de degradación que Vercel Blob (M5) o Auth0 (M0) en stub.
- **`dashboard/app/admin/layout.tsx`** (NUEVO) — no existía layout propio para `/admin/*`;
  este trae `/api/me` y `/api/stores` (ambos ya existían, M0/M3 — "reciclar antes de crear")
  y monta `SupportButton` una sola vez para que lo hereden `/admin`, `/admin/catalogo`,
  `/admin/marca` y `/admin/analitica` sin repetirlo en cada página.
- **Nivel: admin, no superadmin.** El plan no trae una línea `**Nivel:**` explícita en M8; se
  interpretó como admin-only porque el superadmin *es* altavision — no tiene sentido que se
  contacte a sí mismo, y no tiene `tenant`/`tienda` que prellenar. Queda anotado aquí por si
  esa lectura no era la intención.
- **`dashboard/.env.local.example`** — `SUPPORT_WHATSAPP` y `SUPPORT_EMAIL` documentadas (ver
  "Setup de plataformas" abajo). Sin ellas en dev, el botón sigue funcionando solo con mailto
  a `soporte@altavision.ai` (default hardcodeado, mismo patrón que `ventas@altavision.ai` en
  `/admin`).

Sin correr en el navegador — `npm install` sigue pendiente en esta máquina (Node 18), igual
que M0–M7. `python tests.py` no debería moverse (M8 no toca el backend); se corrió para
confirmar.

---

### M9 — Superadmin completo (req. 9)
**Depende de:** M1, M6.

- Tabla de tenants: plan, status, `last_payment_at`, `next_due_at`, # tiendas, conversaciones del mes
  contra el límite del plan (M6 — badge al 80%),
  y un badge rojo si `next_due_at < today`.
- Editar plan, fechas de pago, suspender/reactivar (`status='suspendido'` → `POST /chat` responde 403 y
  `chat.html` muestra "servicio no disponible").
- Alta de usuarios (email + rol + tenant) — la pre-autorización de M0.
- **Decisión revisada (post-M10):** el superadmin no tiene un dashboard aparte y recortado — entra a
  **las mismas 4 pantallas del admin** (Panel, Catálogo, Marca, Analítica) de cualquier tenant, **con
  edición real**, no solo lectura. Reemplaza la versión anterior de este punto ("modo lectura, reusando
  componentes"), que dejó Catálogo/Marca como resúmenes recortados en vez de las pantallas de verdad —
  decisión explícita del usuario, tomada al ver el resultado.
  - Backend: los routers de M3/M5/M7 (`catalog_routes.py`, `branding_routes.py`, `analytics_routes.py`)
    resuelven el tenant/store de la URL en vez de solo `user["tenant_id"]`, y permiten la operación si
    `user["role"] == "superadmin"` **o** el tenant coincide con el del usuario — un admin normal sigue
    sin poder tocar nada fuera del suyo.
    (`admin_routes.py` no cambia: ya era 100% superadmin.)
  - Frontend: `/admin/*` deja de asumir "el tenant del usuario logueado" — recibe opcionalmente un
    tenant/store de contexto (ej. `/superadmin/[tid]/admin/catalogo`, o un query param), y son las
    MISMAS 4 páginas para los dos roles, sin duplicar pantallas. `/superadmin/[tid]/analitica` que ya
    existe se vuelve la plantilla a seguir para Catálogo y Marca, no algo que se descarta.

**No construir:** auditoría, facturación. **Ya no aplica:** la restricción de "impersonation con sesión
real" que tenía esta lista antes — se revirtió a propósito (ver "Decisión revisada" arriba): el
superadmin SÍ edita como el admin, es lo que se acaba de pedir y construir.

#### Estado de la implementación (2026-08-30)

Construido y verificado contra Postgres local (crear tenant + tienda, editar
fechas de pago, suspender/reactivar con el efecto real en `/chat` y
`/public/config`, un admin normal no puede suspender):

- **`hardware/admin_routes.py`** — `GET /tenants` gana `store_count` (subquery),
  `GET /tenants/{tid}/stores` gana `item_count` (subquery sobre
  `catalog_items`) — ninguno es endpoint nuevo, solo columnas extra sobre lo
  que M1 ya devolvía. Dos endpoints nuevos, ambos bajo `require_superadmin`
  (todo el router ya cuelga de ahí): `PUT /tenants/{tid}/payment`
  (`last_payment_at`/`next_due_at`, `date | None` — `None` limpia el campo) y
  `PUT /tenants/{tid}/status` (`activo`/`suspendido`, 422 si no es uno de los
  dos). Self-check offline ampliado en `python admin_routes.py`.
- **`hardware/db.py`** — `load_store_by_token` deja de filtrar
  `t.status = 'activo'` en el SQL y ahora regresa `(store, suspended)`: `store`
  es `None` solo si el token no existe en absoluto, `suspended` es `True`
  cuando la tienda existe pero su tenant no está activo. Antes de este cambio
  un tenant suspendido y un token borrado eran indistinguibles (ambos `None`).
  Mismo caché TTL 60s de siempre — suspender tarda hasta 60s en reflejarse en
  `/chat`, igual que un cambio de marca (M5).
- **`server.py`** — `GET /public/config` y `POST /chat` leen la tupla nueva:
  `suspended` → 403 `"Servicio no disponible"` (antes del cambio caían al mismo
  404 que "tienda no encontrada"); `store is None` sigue siendo 404. Verificado
  en vivo: token inexistente → 404, token de tenant suspendido → 403, y el 403
  aparece solo después de que expira el caché de 60s (esperado, no un bug).
- **`dashboard/public/chat.html`** — `loadBrand()` distingue `res.status===403`
  (tenant suspendido) de cualquier otro `!res.ok` (token inválido/borrado) y
  pinta un mensaje distinto para cada caso. `sendMessage()` ganaba un bug real
  encontrado durante la verificación: antes de este cambio, un 403 a media
  conversación (el superadmin suspende mientras el cliente escribe) se leía
  como si fuera un stream SSE vacío — el bloque de "escribiendo…" se quedaba
  colgado para siempre sin mensaje de error. Ahora corta antes de entrar al
  lector de SSE, muestra "servicio suspendido temporalmente" y bloquea el
  input; cualquier otro `!res.ok` cae al mensaje genérico de conexión de
  siempre.
- **`dashboard/`** — `app/superadmin/page.tsx`: columna "Tiendas" (`store_count`)
  y badge rojo "pago vencido" cuando `next_due_at < hoy` (comparación de
  strings ISO), además de un formulario "Nuevo superadmin" (alta de usuario sin
  tenant — el que ya existía en M1 solo daba de alta admins atados a un
  tenant). `app/superadmin/actions.ts` gana `updatePayment`, `updateStatus`,
  `createSuperadmin`. `app/superadmin/[tid]/page.tsx`: formulario de fechas de
  pago, botón Suspender/Reactivar (rojo/verde según el estado actual, con el
  nuevo `status` en un `<input hidden>` — mismo patrón de `.bind` que el resto
  de las acciones de esta pantalla), sección de Marca **solo lectura** (swatches
  de los 4 campos `brand_*` de M5 — sin formulario de edición, a propósito: eso
  es un módulo de admin, no de superadmin, y editar desde aquí sería la
  impersonation que el plan prohíbe construir), tabla de Tiendas con columna
  "Catálogo" (`item_count` + `catalog_updated_at`, reusa el formato de
  `/admin/catalogo` de M3), y links a "QRs de esta cadena" / "Analítica".
  **`app/superadmin/[tid]/analitica/page.tsx`** (NUEVO) — importa y reusa
  `AnalyticsView` de `app/admin/analitica/view.tsx` (M7) **tal cual, sin
  copiarlo**: como ese componente ya es de solo lectura (consulta + exporta
  CSV, nunca escribe), reusarlo cumple literalmente "modo lectura" sin
  construir una vista aparte — solo cambia de dónde sale la lista de tiendas
  (`GET /api/admin/tenants/{tid}/stores` en vez de `GET /api/stores`).
  **`app/superadmin/qr/page.tsx`** — gana `?tenant=<slug>` para filtrar a las
  sucursales de un tenant (reusa M4 sin tocar `qr-card.tsx`); el link "QRs de
  esta cadena" de `[tid]/page.tsx` apunta ahí. `npx tsc --noEmit` no reporta
  errores nuevos — los 3 que sí salen (`qrcode` sin instalar, un `status`
  duplicado) son preexistentes de M3/M4, no tocados aquí. **Front sin correr
  de punta a punta** (`npm install` pendiente, Node 18 en la máquina), igual
  que M0–M8.

Prueba manual del backend (con `DEV_AUTH_BYPASS`), incluyendo el efecto real de
suspender más allá del caché de 60s:

```bash
cd hardware && DEV_AUTH_BYPASS=alexmova13@gmail.com ../venv/bin/uvicorn server:app --port 8090
SA='-H X-Dev-Email:alexmova13@gmail.com'
TID=$(curl -s $SA -H content-type:application/json -XPOST localhost:8090/api/admin/tenants \
  -d '{"name":"M9 Test Co","slug":"m9test"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s $SA -H content-type:application/json -XPOST localhost:8090/api/admin/tenants/$TID/stores -d '{"name":"Sucursal Uno"}'
TOKEN=$(curl -s $SA localhost:8090/api/admin/tenants/$TID/stores | python3 -c 'import sys,json;print(json.load(sys.stdin)[0]["qr_token"])')
curl -s $SA localhost:8090/api/admin/tenants | python3 -c 'import sys,json;print([t for t in json.load(sys.stdin) if t["slug"]=="m9test"][0])'
#   -> store_count: 1
curl -s $SA -H content-type:application/json -XPUT localhost:8090/api/admin/tenants/$TID/payment \
  -d '{"last_payment_at":"2026-07-01","next_due_at":"2026-08-01"}'
curl -s $SA -H content-type:application/json -XPUT localhost:8090/api/admin/tenants/$TID/status -d '{"status":"suspendido"}'
# ... esperar 60s (TTL del caché de load_store_by_token) ...
curl -s -o /dev/null -w '%{http_code}\n' "localhost:8090/public/config?t=$TOKEN"                              # -> 403
curl -s -XPOST localhost:8090/chat -H content-type:application/json \
  -d "{\"session_id\":\"s1\",\"message\":\"hola\",\"token\":\"$TOKEN\"}"                                       # -> {"detail":"Servicio no disponible"}
curl -s -o /dev/null -w '%{http_code}\n' -XPOST localhost:8090/chat -H content-type:application/json \
  -d '{"session_id":"s1","message":"hola","token":"noexiste"}'                                                 # -> 404 (token inexistente, no 403)
curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Dev-Email: nadie@m9test.com' -H content-type:application/json \
  -XPUT localhost:8090/api/admin/tenants/$TID/status -d '{"status":"activo"}'                                  # -> 403 (no es superadmin)
```

**Duda/decisión de alcance a señalar:** el plan no escribió una línea
"**Aceptación:**" explícita para M9. Se verificó contra los 4 bullets + "No
construir", igual que hizo M6/M7. No se agregó ninguna variable/cuenta/servicio
nueva a "## Setup de plataformas" — M9 no toca nada que no estuviera ya
provisionado (mismo Postgres, mismo Auth0 en stub).

#### Estado de la implementación — Catálogo y Marca reales para superadmin (2026-08-30, post-M10)

Ejecuta la "Decisión revisada (post-M10)" de arriba: `/superadmin/[tid]` ya no
enseña resúmenes recortados de catálogo (solo `item_count`) ni de marca (solo
un `<img>` + swatches de solo lectura) — ahora son links a las pantallas
REALES de admin (`/superadmin/[tid]/catalogo`, `/superadmin/[tid]/marca`),
con edición real, igual que `/superadmin/[tid]/analitica` ya hacía desde el
M9 original.

- **Backend.** `catalog_routes.py` (`_owned_store`) y `analytics_routes.py`
  (`_store_and_features`) **ya** permitían `user["role"] == "superadmin"` sin
  importar su `tenant_id` — no se tocaron. El único router que bloqueaba al
  superadmin era `branding_routes.py`: `_require_tenant` tronaba 403 si
  `user["tenant_id"]` era `None`, que es siempre el caso de un superadmin.
  Se reemplazó por `_resolve_tenant(user, tenant_id)`:
  - `role == "superadmin"` → el tenant sale de `?tenant_id=` en el query
    string (400 si falta — un superadmin no tiene tenant propio que asumir).
  - admin normal → su propio `user["tenant_id"]` de siempre; si además manda
    un `?tenant_id=` que no es el suyo, 403 — la regla de frontera no se
    relaja para el rol admin, solo se agrega la excepción de superadmin.
  `GET/PUT /api/branding` y `POST /api/branding/logo` ganan el query param
  opcional `tenant_id`. Self-check ampliado en `python branding_routes.py`
  (admin propio, admin pidiendo otro tenant → 403, superadmin sin tenant_id →
  400, superadmin con tenant_id → pasa).
- **Frontend — mismas 4 pantallas, no duplicadas.** Se extrajo la
  presentación de cada pantalla de admin a un componente reusable, exactamente
  el patrón que ya usaba `/superadmin/[tid]/analitica` con `AnalyticsView`:
  - `app/admin/catalogo/view.tsx` (NUEVO) — `CatalogoView({ stores })`, la
    lógica que antes vivía inline en `page.tsx` (una `Card` + `UploadForm`
    por tienda). `app/admin/catalogo/page.tsx` ahora solo hace el fetch de
    `/api/stores` (tiendas del usuario) y renderiza `<CatalogoView>`.
    `app/superadmin/[tid]/catalogo/page.tsx` (NUEVO) hace el mismo fetch pero
    de `GET /api/admin/tenants/{tid}/stores` (M1, ya trae `item_count`) y
    renderiza el mismo `<CatalogoView>` — el `UploadForm` que ya tenía llama
    `POST /api/stores/{id}/catalog`, que ya validaba "dueño o superadmin", así
    que la edición es real sin tocar ese archivo.
  - `app/admin/marca/view.tsx` (NUEVO) — `MarcaView({ tenantId? })`: si
    `tenantId` está ausente pide `/api/branding` (el tenant del usuario);
    si viene, pide `/api/branding?tenant_id=`. `app/admin/marca/page.tsx`
    renderiza `<MarcaView />` sin prop. `app/superadmin/[tid]/marca/page.tsx`
    (NUEVO) renderiza `<MarcaView tenantId={tid} />`. `BrandingForm` y sus
    Server Actions (`updateBranding`, `uploadLogo`) ganan un `tenantId?`
    opcional que se reenvía como el mismo query param al PUT/POST — así el
    guardado de colores y la subida de logo quedan sobre el tenant correcto
    también quedando editados de verdad, no solo mostrados.
  - `app/superadmin/[tid]/page.tsx`: se quitó la columna "Catálogo"
    (`item_count`) de la tabla de tiendas y la Card "Marca" de solo lectura
    (swatches + `<img>`). En su lugar, la fila de links ganó "Catálogo →" y
    "Marca →" junto a los ya existentes "QRs de esta cadena →" y
    "Analítica →" — mismo tratamiento para las 4 pantallas.
- **Selección de tienda con varias sucursales — decisión tomada:** Catálogo
  sigue el patrón que ya tenía `/admin/catalogo` (no uno nuevo): una `Card`
  con su propio `UploadForm` **por tienda**, todas visibles a la vez — no
  hace falta un selector porque subir catálogo es una acción por tienda, no
  un reporte que se arme sobre una sola. Marca no tiene este problema: es un
  campo del tenant, no de la tienda (`tenants.brand_*`), así que no hay nada
  que elegir — el único lugar donde SÍ hay una tienda a elegir es el iframe
  de preview del chat dentro de `BrandingForm`, que ya tomaba `stores[0]` sin
  selector desde M5 y no se tocó. Analítica y QR, que sí necesitan elegir
  tienda (un reporte o un cartel por sucursal), ya resolvían esto con un
  `<select>` (`AnalyticsView`) o listando todas las tarjetas (`/superadmin/qr`)
  — sin cambios, este módulo no los toca.
- **Verificado contra Postgres local** (`DEV_AUTH_BYPASS`): dos tenants
  (A y B) con un admin cada uno; como superadmin, `POST /api/stores/{id}/catalog`
  sobre la tienda de A subió 8 productos (confirmado con `SELECT count(*) FROM
  catalog_items WHERE store_id=...` → 8) y `PUT /api/branding?tenant_id=<A>`
  cambió `brand_accent` (confirmado con `SELECT brand_accent FROM tenants
  WHERE id=...` → el valor nuevo). `admin@tenantb.com` (admin normal de B)
  recibió **403** en catálogo, estado de catálogo, marca (GET y PUT) y
  analítica de la tienda/tenant de A, y **200** editando su propia marca
  (sin `tenant_id`) — la regla de frontera se mantiene para admin, la
  excepción es solo para superadmin.
- `npx tsc --noEmit` y `npm run build` (Next 14, dashboard/) verdes, incluyendo
  las dos rutas nuevas (`/superadmin/[tid]/catalogo`, `/superadmin/[tid]/marca`)
  en la salida del build. `python tests.py` verde (no toca el cerebro).

---

### M10 — Diseño visual del dashboard
**Depende de:** M3–M9 (todas las pantallas construidas). **Va el último, siempre.** **Nivel:** ninguno —
es infraestructura de frontend, no una feature que admin o superadmin consuman.

Hoy el dashboard **no tiene diseño**: cada módulo (M0–M9) se construyó con estilos inline pelones a
propósito y lo dejó anotado ("estilos inline como el resto"). Tailwind y shadcn/ui, que la tabla de
stack da por hechos, **nunca se instalaron**. M10 es esa pasada, y va al final por una razón concreta:
estilar contra un blanco móvil —pantallas que todavía cambian de forma con cada módulo— es retrabajo
garantizado. Cuando M10 arranca, las 8 pantallas ya existen y no se van a mover.

- Instalar **Tailwind + shadcn/ui** en `dashboard/` (`npx shadcn@latest init`).
- Copiar los **valores** de color y tipografía de `av-landing/tailwind.config.cjs` al config del
  dashboard. Es referencia visual, no dependencia de build: se copian los tokens, no se importa el
  archivo (CLAUDE.md, "Diseño visual" — la ruta puede no existir en otra máquina).
- Reestilar las pantallas que ya existen, sin tocar su comportamiento: `/superadmin`,
  `/superadmin/[tid]`, `/admin`, `/admin/catalogo` (M3), `/admin/marca` (M5), `/admin/analitica` (M7),
  el botón de soporte (M8) y la vista de lectura de superadmin (M9). Componentes compartidos —tabla,
  formulario, drop zone, tarjeta, badge— salen de shadcn una vez y se reusan.
- Un **layout con navegación** (barra lateral o superior) que reemplace los `<Link>` sueltos de hoy y
  separe visualmente el árbol `/admin/*` del `/superadmin/*`.
- **`chat.html` queda fuera.** Es estático y ya tiene su identidad por tenant vía `applyBrand()`
  (M2/M5); no se le mete Tailwind ni build.

**No construir:** rediseño de UX o de flujos (M10 cambia el aspecto, no el recorrido), dark mode,
theming por usuario, fuentes por cliente, animaciones, un design system propio más allá de lo que
shadcn ya trae, pantallas nuevas que no correspondan a un módulo ya construido.
**Aceptación:** las pantallas existentes se ven con la identidad de altavision (colores, tipografía y
botones de `av-landing`); `npm run build` pasa; ninguna ruta cambió de comportamiento — solo de piel;
`python tests.py` sigue verde (M10 no toca el backend). Todo módulo posterior a M10, si lo hubiera,
entrega su pantalla ya estilada.

#### Estado de la implementación (2026-08-30) — redo

La primera pasada de M10 instaló Tailwind + shadcn/ui y copió solo los **valores** de color/tipografía
de `av-landing/tailwind.config.cjs` (hex sueltos, sin ver el código real de ningún producto terminado)
y quedó demasiado plana: sidebar de un solo color sin logo real ni iconos, tablas sin jerarquía, texto
plano en vez de badges/iconos. No era el nivel de pulido que el usuario esperaba de un producto en
producción. Este redo estudió el código y diseño completo de las dos referencias antes de tocar nada
(no solo hex sueltos):

- **`av-landing/`** — paleta y tipografía (ya se seguía) confirmadas contra `tailwind.config.cjs` y
  varias `src/pages/*.jsx` reales.
- **`AV-Platform/frontend/`** (`app.altavision.ai`, dashboard hermano en producción) — nivel de pulido:
  `src/components/layout/{Sidebar,SuperAdminSidebar,Header,DashboardLayout,SuperAdminLayout}.jsx`, su
  `tailwind.config.js` (escalas `accent`/`success`/`warning`/`danger`, `boxShadow.soft*`), y varias
  pantallas (`Dashboard.jsx`, `superadmin/SuperAdminDashboards.jsx`, `StatCard.jsx`, `Badge.jsx`).

**Cambios concretos:**
- Logo real (`public/brand/logo-horizontal-color.svg`, copiado de `AV-Platform/frontend/public/brand/`
  a `dashboard/public/brand/` — antes había un SVG suelto en la raíz de `public/`, sin esa carpeta).
- `dashboard-shell.tsx` + `nav-link.tsx` rehechos: sidebar blanco con iconos `lucide-react` reales por
  sección (ya estaban importados, M10 v1 no los usaba visualmente), pill activo con gradiente
  verde→azul de marca (mismo que `Sidebar.jsx`), y footer de usuario con avatar de iniciales + email +
  rol (`/api/me`), antes ausente. `/admin` y `/superadmin` ya no se distinguen por color de sidebar
  (navy vs ink) sino por el label del grupo y el contenido del nav — mismo criterio que AV-Platform
  (dos sidebars, mismo componente `NavItem`).
- `tailwind.config.js`: agregadas las escalas `accent-{50..950}`, `success-*`, `warning-*` y
  `boxShadow.soft/-md/-lg` de AV-Platform, mezcladas con los tokens shadcn existentes (no reemplazadas).
- `globals.css`: `--background` pasó de blanco plano a un gris claro (`240 5% 96%`, ~zinc-100) para que
  las tarjetas blancas con `shadow-soft` tengan contraste, igual que el canvas de `DashboardLayout.jsx`.
- `/superadmin` (tabla de tenants) se convirtió en una cuadrícula de tarjetas (`TenantCard`), mismo
  patrón que `SuperAdminDashboards.jsx` — antes era una `<Table>` plana.
- Badges de estado/plan con tonos semánticos (`success`/`warning`, variantes nuevas en
  `components/ui/badge.tsx`) en vez de clases sueltas (`bg-amber-200`) repetidas por pantalla.
- Texto de UI revisado por mayúsculas/minúsculas consistentes (títulos, badges, botones); "altavision"
  en minúsculas se dejó intacto donde aparece como texto de marca (igual que en `av-landing`).
- La premisa de que `lucide-react: "^1.37.0"` en `package.json` era una versión inventada resultó
  **falsa** — se verificó contra el registro real de npm (`npm view lucide-react versions`) y 1.37.0
  existe y ya estaba instalada funcionando; no se tocó.

**Verificado:** `npm run build` pasa limpio (10 rutas, sin errores de tipo); `python tests.py` sigue en
verde (M10 no toca el backend). Ninguna ruta, Server Action ni endpoint cambió de comportamiento.

**Lo que no se pudo igualar 1:1 con Next.js/shadcn tal cual:** AV-Platform es Vite + React Router con
dark mode real (`darkMode: 'class'`, toggle en el Header) — este dashboard es Next.js App Router sin
dark mode a propósito (mismo "No construir" de arriba), así que el sidebar/header no tienen el par de
clases `dark:*` que sí existen en `Sidebar.jsx`/`Header.jsx`; se tradujo solo la versión clara. Tampoco
se replicó el sidebar colapsable en móvil (`open`/`onClose` + overlay) de `Sidebar.jsx` — es interacción
nueva, no estaba en el alcance ("cero comportamiento nuevo") y las 8 pantallas ya no tenían ese patrón.

---

### M11 — Analítica de carrito y ventas
**Depende de:** M7 (extiende `/api/analytics`) y del carrito (`orders_routes.py`, construido después
de M7 — ver la nota de reversión arriba). **Nivel:** admin, mismo gating de M6 (`analytics_advanced`).

5 secciones nuevas, mismo criterio que M7 (SQL puro sobre `events`/`orders`, sin LLM, sin job
nocturno):

| Tarjeta | Query | Responde |
|---|---|---|
| Más agregados al carrito | `kind='add_to_cart'` agrupado por sku | "qué se agrega más" |
| Se muestran pero no se agregan | `card_shown` ⟕ `add_to_cart` por `(session_id, sku)`, sin match | "se lo enseñé y no lo quiso" |
| Ticket promedio | `avg(orders.total)`, creado vs. completado lado a lado | "cuánto deja cada venta" |
| Total de ventas | `sum(orders.total)`, creado vs. completado lado a lado | "cuánto se vendió" |
| Tiempo de atención | `max(ts) - min(ts)` de `user_message` por sesión, promedio + mediana | "cuánto dura una conversación" |

- Dos `kind` nuevos en `events` (sin tabla ni migración): `card_shown` (server-side, `agent._run_tools`
  al pintar una card) y `add_to_cart` (el navegador, `POST /public/cart` al pulsar "Agregar" —
  `orders_routes.py`, mismo patrón de auth por token que `/public/orders`). Ninguno de los dos
  necesita más que `skus=[sku]`.
- Ticket/ventas se muestran **creado y completado lado a lado**, no solo completado — la brecha
  delata si el mostrador no está cerrando órdenes en `/ordenes`.
- Gating: las 5 bajo `analytics_advanced` (igual que "sin resultado"/CSV) — sin flag nuevo en
  `plans.py`. Sin el plan, viajan como `null`, mismo contrato que `zero_results`.
- Retención: el embudo (agregados/mostrados/tiempo de atención) hereda la ventana de 180 días de
  `events`; ticket y ventas no, porque salen de `orders`, que no se borra.

**No construir:** atribución de ingresos por canal, cohortes, carrito persistente entre sesiones,
loggear el stepper `+/−` del diálogo (solo el botón "Agregar al carrito" cuenta como "agregado").
*ponytail: si hace falta abandono de carrito con cantidades (no solo sku), el upgrade es loggear el
`+/−` también — hoy es ruido, cuenta clicks de ajuste, no intención de compra.*

---

### M13 — Fichas técnicas en PDF
**Nivel:** solo superadmin (sube, revisa y asigna). **Planes:** todos, sin flag en `plans.py` — mejora
la calidad del asistente base. **Asignación:** por tienda.

El superadmin sube PDFs de fabricantes (Retex: ~20, varios por marca) a una biblioteca global y
escoge por tienda cuáles aplican. El asistente los usa para dos cosas, sin que decidan nunca qué
productos hay (eso sigue saliendo solo de `search_catalog`):
1. **Datos técnicos y cantidades**: `consultar_fichas` va antes que `web_fetch`/`web_search` en
   `<quantities>` y `<product_facts>`.
2. **Síntomas y trabajos** ("tengo salitre"): siguen yendo al vendedor, pero con
   `mandar_a_vendedor_con_ficha` — mensaje de plantilla + 1–2 citas literales verificadas por código
   (y por un revisor que descarta pasos peligrosos) + aviso de confirmar con el vendedor + tarjetas
   de los productos que nombra la página y la tienda tiene + link al PDF en esa página. En tiendas
   con fichas, mandar al vendedor sin revisar las fichas primero se rechaza en código.

**Estado de la implementación (2026-09-27):** construido.
- `schema/011_documentos.sql` (`documentos` con el PDF en `bytea`, `documento_paginas` con
  `tsvector`, `store_documentos`), `db.py` (`guardar_documento`, `buscar_fichas`, …),
  `documentos_routes.py` (`/api/admin/documentos*`, `/api/admin/stores/{sid}/documentos`,
  `GET /public/documentos/{id}.pdf`), tools en `agent.py` + espejo en `main.ipynb`,
  `/superadmin/documentos` (subir + revisar texto por página + biblioteca) y la tarjeta
  "Fichas técnicas (PDF)" en `/superadmin/[tid]/catalogo`, link en `chat.html`.
- Cambios contra el plan, por lo que salió al construirlo: pdfminer.six en vez de pypdf (con pypdf los títulos de sección quedaban todos arriba de la página); el PDF va en Postgres y no en Vercel Blob
  (no hay `BLOB_READ_WRITE_TOKEN` local, así no se podía probar); `consultar_fichas` ya no filtra por
  documento (en el eval Haiku escogió la ficha equivocada y el filtro nunca ayudó).
- `eval_fichas.py`: 97% de acierto en top 3 (30 preguntas, 3 corridas) con búsqueda de texto de
  Postgres → sin embeddings. Resultados e historia en `eval_resultados.md`.
- Segunda vuelta (mismo día): candado de "fichas antes que vendedor", revisor de citas (18/18 en
  frases fuera de sus ejemplos), aviso, citas enfocadas en pasos con producto y tarjetas con candado
  por página. Detalle y por qué de cada pieza en CLAUDE.md, "Fichas técnicas en PDF".
- Tercera vuelta (mismo día): búsqueda híbrida con Voyage (palabras + vectores + frase del cliente +
  productos exactos + empujón por guía; 93%/90% con 49 fichas), aviso de producto, `preguntar_guia`,
  candado para no rendirse cuando ya eligió página, y subida directa a Railway con ticket (hasta 50
  MB). Partir por secciones se probó y se descartó. Ver CLAUDE.md.

**No construir:** "sobre pedido" (productos de los catálogos que la tienda no tiene en su CSV —
pospuesto por decisión), OCR de PDFs escaneados, embeddings (solo si el eval baja de 90% con más
fichas; ver CLAUDE.md).

---

### M14 — Asistente en línea (antes "From Home")
**Nivel:** superadmin lo prende por tenant; admin lo configura y ve los pedidos. **Producto aparte, no
depende del plan.** Detalle de cómo funciona en `CLAUDE.md` → "Asistente en línea (M14)".

Decisiones del usuario (2026-10-05): independiente del plan (existe el plan `en_linea` para quien solo compra
esto); límite de conversaciones manual del superadmin que **corta**; catálogo propio / de una sucursal / de
todas (con "todas" se recoge en una sola sucursal — pendiente revisar con cada cliente); recogida que elige
el cliente o sucursal fija; envío con costo fijo + gratis desde $X, solo con tarjeta, prendible/apagable;
rango de días de entrega para recoger y para envío; recoger pide nombre, teléfono y correo; envío pide
dirección completa; casilla "Necesito factura" (se contacta al cliente, sin datos fiscales); paquetería y
guía opcionales al marcar enviado; los de recoger salen también en el mostrador; un link sin pagar no se
muestra; exportar a Excel; analítica Todo / En línea / sucursal; proveedor de pago modular (solo NetPay);
panel en `app.altavision.ai` y `<tenant>.altavision.ai` = asistente en línea; sin paquetería integrada.

#### Estado de la implementación (2026-10-05)
Construido, sin commit:
- `schema/022_online.sql`; `plans.py` (plan `en_linea`); `admin_routes.py` (`PUT /tenants/{tid}/online`,
  la fila online fuera de QR y de `max_stores`); `db.py` (`load_store_by_slug`, gating por `online_enabled`,
  `_catalog_ids`, `_online_config`, `online_conversations`, `create_order(extra=)`); `server.py`
  (`/public/config?slug=`, corte por límite, `"online"` en features); `agent.py` (perfil `<online_orders>`,
  textos `*_online`); `orders_routes.py` (`en_linea()`, `/api/orders/online`, `.xlsx`, guía al completar,
  mostrador sin envíos); `online_routes.py` (config); `pagos.py` + `branding_routes` (proveedor);
  `analytics_routes._scope`; `usage_routes` (límite del en línea).
- Dashboard: `middleware.ts` (raíz del subdominio → chat), `chat.html` (modo en línea), `/admin/en-linea`,
  `/admin/en-linea/configuracion`, `/ordenes/en-linea`, `/superadmin/[tid]/en-linea` (link «En línea →» en el tenant), selector de
  analítica, selector de proveedor en Marca, badges EN LÍNEA en el mostrador.
- Verificado en local contra Postgres + `netpay_fake.py`: pedido de recoger (pago en tienda), pedido de envío
  pagado con link, tomar y marcar enviado con guía, Excel, analítica Todo/En línea, corte por límite (403),
  chat de sucursal sin cambios. `tests.py` + self-checks verdes (salvo `test_search_catalog`, que ya fallaba).
- **Pendiente:** aviso de privacidad nuevo (lo escribe el usuario); prueba en vivo con el modelo real (el
  prompt en línea no se ha corrido contra Claude); DNS/Vercel: el wildcard `*.altavision.ai` y que el panel
  responda en `app.altavision.ai`; NetPay real sigue sin probarse.

### M15 — Campañas del asistente en línea
**Nivel:** admin (y superadmin con `?tenant_id=` en la API; sin página propia en `/superadmin`). Solo con el
en línea prendido. Detalle en `CLAUDE.md` → "Campañas (M15)".

Decisiones del usuario (2026-10-06): un link `<tenant>.altavision.ai/<campaña>` por oferta; el mensaje de la
campaña **se manda solo al abrir** (cuenta como conversación y contra el límite del en línea); el agente sabe
de la oferta por el system prompt; el cupón **se crea dentro del formulario de la campaña** (mismo sistema de
cupones, con SKUs); personalización: título, subtítulo, imagen y color de acento; resultados por campaña
(conversaciones, pedidos, ventas).

#### Estado de la implementación (2026-10-06)
Construido, sin commit:
- `schema/025_campaigns.sql`; `campaigns_routes.py` (CRUD, imagen, productos, `cargar` con caché 60 s);
  `server.py` (`/public/config?c=`, `campaign` en `/chat`, evento `campaign` por sesión); `agent.py`
  (`Store.campaign`, `build_campaign`, bloque al final del system sin `cache_control`); `coupons_routes.py`
  (`CouponTerms`, `validar_skus`, `publico`, `catalog_products`); `branding_routes.subir_blob` (lo usan logo,
  carteles y campañas).
- **Bug previo arreglado:** un cupón del en línea con catálogo de una sucursal o de todas no aceptaba SKUs
  (se validaban contra las filas propias del en línea, que no tiene) y el buscador salía vacío.
- Dashboard: `middleware.ts` (`/<campaña>` en el host del tenant → chat), `chat.html` (banner, acento, cupón
  puesto, mensaje automático), `/admin/en-linea/campanas` (lista con resultados + nueva) y `/[id]` (editar,
  imagen), entrada «Campañas» en el menú.
- Verificado en local: API (crear con cupón, repetido 409, SKU fuera del catálogo 422, slug con forma de
  token 422, editar/desactivar también el cupón, borrar con su cupón), `/public/config` con y sin campaña,
  números por campaña (link sin pagar no cuenta), ruteo del middleware, crear desde el formulario en el
  navegador. `tests.py` (`test_campanas`) + self-checks verdes, `tsc` y `npm run build` limpios.
- **Pendiente:** prueba en vivo del chat con campaña contra Claude (abrir el link ya llama al modelo; espera
  OK del usuario, ≤ $0.50); subir la imagen contra Vercel Blob real.

## Orden y paralelismo

```
MC Blindar el chat actual   (independiente — arregla bugs de hoy, va primero)
 │
M0 Fundación
 └─ M1 Superadmin mínimo
     ├─ M2 Chat multi-tenant ──┬─ M3 Catálogo CSV
     │                          ├─ M5 Branding
     │                          └─ M7 Analítica  (necesita el logging de M2)
     ├─ M4 QRs        (paralelo)
     ├─ M6 Planes     (paralelo)
     └─ M9 Superadmin completo  (después de M6)
M8 Soporte — paralelo a cualquier cosa después de M0
M10 Diseño visual del dashboard — el último, cuando M3–M9 ya están construidas
```

MC → M0 → M1 → M2 es la ruta crítica y va en serie. MC no depende de nada y se puede empezar hoy;
es el único módulo que entrega valor a la tienda que ya está en producción. Después, M3/M4/M5/M6/M8 pueden repartirse entre agentes
distintos: tocan tablas y pantallas distintas. M7 va al final porque quiere datos acumulados, y
**M10 va después de M7** — estila pantallas que ya no cambian de forma.

**Regla para todo agente** (CLAUDE.md, "Construcción por módulos"): al terminar tu módulo, la app entera
sigue funcionando. Correr `python tests.py` y abrir el chat de una tienda real antes de dar por cerrado.

---

## Verificación end-to-end

Después de M5, el recorrido completo debe funcionar de corrido:

1. `cd hardware && uvicorn server:app --reload` · `cd dashboard && npm run dev`
2. Superadmin entra a `/superadmin`, crea tenant "Ferretería Chiconcuac", su tienda con el `store_map`
   de `server.py:26-36`, y un usuario admin.
3. Ese admin entra, sube `hardware/catalog.csv` en `/admin/catalogo` → ve "38 productos, hace 1 minuto".
4. En `/admin/marca` pone acento rojo `#e21f26` y navbar `#1c2a56` (los colores reales de ese cliente,
   hoy hardcodeados en `index.html:231-233`).
5. El superadmin baja el SVG del QR de esa tienda en `/superadmin/qr`, junto con el logo y los hex
   de marca — ese es el material que después se le pasa a Claude Design. Escanea el QR con el teléfono.
6. El chat abre en rojo, pregunta "¿cuánta pintura para 100 m² de exterior?" y responde con
   `search_catalog` → `web_search` → `calculate` → tarjeta de producto. **Este es el flujo del ejemplo
   de `<grounding>` en `SYSTEM_GENERIC`: si se rompe, el refactor de M2 rompió el cerebro.**
7. Preguntar por algo que la tienda no tiene ("¿tienen soldadora?") → en `/admin/analitica` aparece en
   "Sin resultado".
8. `python tests.py` desde `hardware/` — sin llave de API y sin internet.

## Estado real del deploy (2026-08-30/31)

Registro de lo que ya está en producción vs lo que falta, verificado contra las plataformas reales
(curl/dig), no contra lo que "debería" estar. Actualizar esta sección cuando cambie algo, en vez de
confiar en memoria de conversación — es lo que le hubiera evitado a esta ronda repetir pasos.

### Railway — backend

- Servicio **`web`**: desplegado, corriendo. Tuvo un crash real por una variable mal nombrada
  (`DATASET_URL` en vez de `DATABASE_URL` — typo, no un bug de código) que dejó al backend intentando
  conectar al Postgres local de docker-compose (`localhost:5433`) en vez del de Railway. Corregido.
- Servicio **Postgres**: agregado, enlazado a `web` vía `DATABASE_URL` como referencia.
- Servicio nuevo para el **cron de retención** (`retention.py`, M7/privacidad): creado, mismo repo,
  `DATABASE_URL` enlazada, cron diario configurado. **Pendiente de confirmar:** que su
  "Custom Start Command" esté en `python retention.py` — si quedó vacío, este servicio corre por
  default el `Procfile` (`uvicorn`), es decir un segundo servidor web innecesario en vez del script.
- **Nunca actives "Cron Schedule" en el servicio `web`** — eso apaga el backend real la mayor parte
  del día (Railway lo interpreta como "todo el servicio corre solo en el horario", no como una tarea
  aparte). El cron va exclusivamente en el servicio nuevo de retención.

### Vercel — dashboard

- Proyecto **`av-assistant-hardware`**: desplegado, conectado al repo.
- Dominio **`app.altavision.ai`**: agregado como dominio propio del proyecto (no alcanza con el
  wildcard, hay que agregarlo aparte). Verificado en vivo (`curl -I https://app.altavision.ai` →
  `307`, con `x-vercel-id` real) — funciona.
- Dominio **`*.altavision.ai`** (wildcard, para el link por tenant de M4): agregado al proyecto pero
  en **"Invalid Configuration"**, a propósito, sin resolver. Vercel exige para wildcards **delegar los
  nameservers completos** del dominio (`ns1.vercel-dns.com`/`ns2.vercel-dns.com` como NS, no como
  CNAME) — un CNAME normal como el de `app` no alcanza. Delegar nameservers mueve TODO `altavision.ai`
  fuera de Cloudflare, lo que rompería el correo de la empresa (MX a `smtp.google.com`, SPF, DKIM,
  DMARC) y los otros subdominios (`contacto`, `enroll`, `registro`) si no se replican esos ~13
  registros en el DNS de Vercel primero. **Decisión: no se hace todavía** — no hay tenants reales
  usando el wildcard hoy, no vale el riesgo de tumbar el correo por una feature sin urgencia.

### Cloudflare — DNS

- `app.altavision.ai` → CNAME → `ns1.vercel-dns.com`, Proxied. Confirmado funcionando.
- `api.altavision.ai` → se cambió de un Railway viejo (`ddb9rhcy.up.railway.app`, probablemente de
  AV-Platform) al nuevo (`web-production-24bf8.up.railway.app`). **Sin confirmar del todo**: responde
  vía Railway y con formato JSON de FastAPI, pero no se pudo verificar con certeza absoluta que sea
  el servicio nuevo y no el viejo — revisar con una petición a un endpoint que solo exista en este
  backend antes de confiar en él para nada real.
- `*.altavision.ai` → CNAME → `ns1.vercel-dns.com` creado, pero no resuelve el wildcard (ver arriba,
  Vercel lo rechaza). Queda ahí sin efecto, no hace daño dejarlo.

### Auth0 — **nada creado todavía**

Ni cuenta, ni tenant, ni Application. Esto es lo que bloquea todo lo demás de seguridad:

- **`app.altavision.ai` hoy es público y sin login.** El código (`app/page.tsx`) hace exactamente lo
  que se documentó siempre: sin `AUTH0_ISSUER_BASE_URL`, manda derecho a `/admin` — es el modo de
  desarrollo (`DEV_AUTH_BYPASS`), nunca pensado para quedar expuesto en el dominio real antes de que
  Auth0 exista. Apuntar `app.altavision.ai` a producción fue anterior a terminar Auth0 — quedó ese
  hueco abierto mientras tanto.
- La pantalla `/login` (mismo lenguaje visual que `AV-Platform/Login.jsx`, adaptada a
  `@auth0/nextjs-auth0`) ya está construida y pasó `npm run build`/`python tests.py` — pero nunca se
  probó el flujo real (login → callback → sesión) porque no hay Auth0 contra qué probarlo.
- Variables que faltan, ninguna puesta: `AUTH0_SECRET`, `AUTH0_BASE_URL`, `AUTH0_ISSUER_BASE_URL`,
  `AUTH0_CLIENT_ID`, `AUTH0_CLIENT_SECRET` (Vercel) y `AUTH0_DOMAIN`, `AUTH0_AUDIENCE` (Railway,
  verificados contra `auth.py:24-25` — `AUTH0_AUDIENCE` ya trae default `https://api.altavision.ai`
  si no se pone).
- **Mientras Auth0 no exista, `/admin` en producción no tiene ninguna barrera real.**

---

## Setup de plataformas (CLAUDE.md pide listarlo)

### Cómo corre hoy (local, sin nada de esto configurado)

M0 arrancó en modo stub para no bloquearse esperando cuentas externas — así sigue hasta que se haga
el setup real de abajo:

- **Postgres:** `docker-compose up` en `hardware/` — Postgres 16 en `localhost:5433` (5432 suele estar
  ocupado). `DATABASE_URL` en `hardware/.env` ya apunta ahí.
- **Auth0:** no existe todavía. `hardware/.env` con `DEV_AUTH_BYPASS=<tu email>` salta la verificación
  de JWT — la identidad se manda por header `X-Dev-Email` en vez de token real, pero el lookup en
  `users` y el 403 de siempre corren igual. `dashboard/.env.local` con `DEV_AUTH_EMAIL=<tu email>` hace
  lo mismo del lado del dashboard.
- **Vercel Blob:** no existe todavía. Sin `BLOB_READ_WRITE_TOKEN`, todo M5 funciona (colores, preview)
  excepto subir un logo — responde 500 con mensaje explícito en vez de fallar oscuro.
- **shadcn/ui CLI (M10):** `npx shadcn@latest` (v4) requiere Node ≥20 y truena en Node 18
  (`ReferenceError: File is not defined` — Node 18 no tiene el global `File` que usa `undici`
  internamente) — la misma versión de Node que este documento pide para `@auth0/nextjs-auth0` v3
  (ver "Comandos de desarrollo" en CLAUDE.md). Con Node 18, usar `npx shadcn@2.3.0 init -y -d` /
  `npx shadcn@2.3.0 add <componentes> -y` — versión anterior sin ese requisito, compatible. Cuando
  el entorno tenga Node 20+, `shadcn@latest` corre normal y esta nota deja de aplicar. Instalar
  Tailwind (`npm install -D tailwindcss@3 postcss autoprefixer && npx tailwindcss init -p`) **antes**
  de correr `init` — esta versión del CLI no lo hace por ti, solo detecta un config existente.

### Qué falta configurar para producción, paso a paso

**1. Auth0** — reemplaza el bypass de arriba:
- Crear cuenta en [auth0.com](https://auth0.com) → un tenant nuevo.
- **APIs** → crear una con audience `https://api.altavision.ai` (identificador, no URL real) → firma RS256.
- **Applications** → crear una **Regular Web App** → en su config, **Allowed Callback URLs**:
  `http://localhost:3000/api/auth/callback, https://<tu-dominio-vercel>/api/auth/callback`.
- De esa Application salen `AUTH0_CLIENT_ID` y `AUTH0_CLIENT_SECRET`. De la cuenta sale `AUTH0_DOMAIN`
  (`algo.us.auth0.com`). `AUTH0_AUDIENCE` es la que pusiste en el paso de la API.
- Sin Actions ni custom claims — el rol (`admin`/`superadmin`) y el `tenant_id` salen de la tabla
  `users` de nuestra base, no de Auth0. Ver la tabla de M0 arriba para la duda abierta sobre `email`
  en el access token.
- **Branding de la pantalla hospedada (Universal Login):** panel de Auth0 → **Branding → Universal
  Login**. Esto es config del lado de Auth0, no código de este repo — sube `logo-mark-blue.svg` (o
  la versión PNG/PNG con fondo, Auth0 no siempre acepta SVG con transparencia según el motor de
  render) como logo, y pon `accent-600` (`#2294D0`) como color primario. Es lo que hace que la
  pantalla de Auth0 a la que `/api/auth/login` redirige (ver `dashboard/app/login/page.tsx`) se vea
  con la marca de altavision en vez del logo genérico de Auth0 — el botón "Iniciar sesión" del
  dashboard no reemplaza esa pantalla, la dispara.

**2. Vercel Blob** (guarda el logo que sube el admin en M5):
- En el proyecto de Vercel → pestaña **Storage** → **Create Database** → **Blob**.
- Te da un `BLOB_READ_WRITE_TOKEN`. **Va en Railway, no en Vercel** — quien sube el archivo es el
  backend de FastAPI (`branding_routes.py`), no el dashboard de Next. Es un error que tenía este
  documento antes: la lista de abajo ya está corregida.
- *¿Por qué Blob y no guardar el archivo en el propio Railway?* El disco de un contenedor de Railway
  es efímero — se borra en cada redeploy, igual que ya pasa con el CSV del catálogo (ver M3). Un logo
  guardado ahí desaparecería con el siguiente push. Vercel Blob da una URL permanente, hecha para esto,
  sin cuenta nueva que crear porque ya usas Vercel para el dashboard.
- Antes de confiar en esto: subir un logo real una vez y confirmar que `branding_routes.py` lee bien
  la respuesta (ver nota de M5 arriba — el código replica el contrato del SDK de memoria, sin poder
  probarlo contra un token real todavía).

**3. Postgres real** — plugin de Postgres en el proyecto de Railway → te da `DATABASE_URL` → se pega
en las env de Railway. El schema se aplica solo (`db.migrate()` corre al arrancar).

**4. Soporte por WhatsApp** (M8) — el botón flotante de `/admin` necesita un número real:
- Número de WhatsApp Business de altavision (o el que atienda soporte), en formato `wa.me`:
  código de país + número, solo dígitos, sin `+` ni espacios (ej. `5215500000000`).
- Se pega como `SUPPORT_WHATSAPP` en las env de Vercel. **No requiere cuenta ni API de
  WhatsApp Business** — `wa.me/<numero>?text=...` abre WhatsApp Web/app con el mensaje
  prellenado, es un link, no una integración.
- `SUPPORT_EMAIL` es opcional (default `soporte@altavision.ai` si no se setea) — solo
  agregarla si el correo de soporte real es otro.

**5. Cron de retención de `events`** (M7, privacidad LFPDPPP) — el script ya existe
(`hardware/retention.py`, verificado contra Postgres local: borra solo lo más viejo que
`EVENTS_RETENTION_DAYS`, deja el resto intacto), falta programarlo:
- En el proyecto de Railway → el servicio del backend → **Settings → Cron Schedule** (o un
  servicio nuevo "Cron Job" apuntando al mismo repo/imagen) → comando `python retention.py`,
  horario diario (p. ej. `0 4 * * *`). Necesita la misma `DATABASE_URL` que el backend.
- `EVENTS_RETENTION_DAYS` es opcional — default 180 (el número que promete `privacidad.html`).
  Solo agregarla a las env de Railway si se quiere otro valor.

### Variables de entorno, por plataforma

- **Railway** (backend): `ANTHROPIC_API_KEY`, `DATABASE_URL` (del plugin de Postgres),
  `AUTH0_DOMAIN`, `AUTH0_AUDIENCE`, `ALLOWED_ORIGINS`, `ANTHROPIC_MAX_CONCURRENCY`,
  `BLOB_READ_WRITE_TOKEN` (M5 — aquí, no en Vercel), `EVENTS_RETENTION_DAYS` (M7, opcional,
  default 180 en `retention.py`).
  Cron diario para la retención de `events`: `python retention.py` (ver "4." arriba).
  **Mantener en 1 instancia** hasta mover `SESSIONS`
  fuera del proceso (ver "Regla de escalado horizontal").
- **Vercel** (dashboard): `AUTH0_SECRET`, `AUTH0_BASE_URL`, `AUTH0_ISSUER_BASE_URL`, `AUTH0_CLIENT_ID`,
  `AUTH0_CLIENT_SECRET`, `AUTH0_AUDIENCE`, `NEXT_PUBLIC_API_URL`, `SUPPORT_WHATSAPP` (M8, opcional —
  sin ella el botón de soporte solo muestra mailto), `SUPPORT_EMAIL` (M8, opcional, default
  `soporte@altavision.ai`).
