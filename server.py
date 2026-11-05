# Backend web — transporte HTTP sobre el cerebro de agent.py.
# El cerebro (SYSTEM_GENERIC, tools, el loop) vive en agent.py y es el espejo de
# main.ipynb (ver CLAUDE.md). Aquí solo queda lo de plataforma: async/SSE,
# sesiones en memoria, resolución de tienda por token, y las rutas de /api/*.
import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

load_dotenv()

import admin_routes  # noqa: E402
import agent  # noqa: E402
import analytics_routes  # noqa: E402
import assets_routes  # noqa: E402
import auth  # noqa: E402 — leen env a nivel módulo; van después de load_dotenv()
import branding_routes  # noqa: E402
import campaigns_routes  # noqa: E402
import catalog_routes  # noqa: E402
import coupons_routes  # noqa: E402
import costos  # noqa: E402
import db  # noqa: E402
import documentos_routes  # noqa: E402
import orders_routes  # noqa: E402
import online_routes  # noqa: E402
import plans  # noqa: E402
import quoting_routes  # noqa: E402
import team_routes  # noqa: E402
import usage_routes  # noqa: E402

logging.basicConfig(level=logging.INFO)
# httpx loggea la URL completa en INFO, y SerpApi lleva la llave en el query (?api_key=...).
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("altavision.chat")

TURN_DEADLINE = 120   # s — tope total del turno, aparte del timeout por intento del SDK
SESSION_TTL = 3600    # s — un cliente parado en un pasillo no vuelve al día siguiente


# --- HTTP ---
@asynccontextmanager
async def lifespan(app):
    db.migrate()          # sync, corre una vez antes de servir
    await db.pool.open()
    yield
    await db.pool.close()


app = FastAPI(lifespan=lifespan)

# M2: cerrar el CORS al/los dominio(s) de Vercel por env. Sin la env (local, tests)
# queda abierto — no hay nada sensible que un navegador ajeno pueda leer en /chat.
_origins = os.getenv("ALLOWED_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin_routes.router)    # M1: CRUD de superadmin bajo /api/admin
app.include_router(catalog_routes.router)  # M3: catálogo por tienda bajo /api/stores
app.include_router(catalog_routes.photos_router)  # «Fotos»: quitar/subir foto de producto bajo /api/catalog/photos
app.include_router(assets_routes.router)   # QR/cartel final por tienda bajo /api/stores
app.include_router(branding_routes.router) # M5: logo y color por tenant bajo /api/branding
app.include_router(usage_routes.router)    # M6: consumo de conversaciones bajo /api/usage
app.include_router(analytics_routes.router) # M7: agregados de events bajo /api/analytics
app.include_router(quoting_routes.router)  # Q1: cotizaciones bajo /api/quotes
app.include_router(orders_routes.router)        # órdenes (admin/user) bajo /api/orders
app.include_router(orders_routes.public_router) # POST /public/orders — lo llama el cliente desde chat.html
app.include_router(team_routes.router)          # alta/baja de empleados bajo /api/team
app.include_router(online_routes.router)         # M14: configuración del asistente en línea bajo /api/online
app.include_router(coupons_routes.router)        # cupones por tienda bajo /api/coupons (admin)
app.include_router(campaigns_routes.router)      # M15: campañas del en línea bajo /api/campaigns
app.include_router(coupons_routes.public_router) # POST /public/coupons/check — lo llama chat.html
app.include_router(documentos_routes.router)        # M13: fichas técnicas en PDF bajo /api/admin
app.include_router(documentos_routes.subida_router) # subir/extraer PDF: directo del navegador, con ticket
app.include_router(documentos_routes.public_router) # GET /public/documentos/{id}.pdf — el link del chat


@app.get("/api/me")
async def me(user: dict = Depends(auth.current_user)):
    tenant = plan = None
    online = sin_precios = False
    creditos = {}
    if user["tenant_id"]:
        row = await db.query_one(
            "SELECT name, plan, online_enabled, sin_precios FROM tenants WHERE id = %s", (user["tenant_id"],)
        )
        if row:
            tenant, plan = row["name"], row["plan"]
            online = row["online_enabled"]
            sin_precios = row["sin_precios"]
            # Quoting: el saldo viaja en /api/me porque el layout del dashboard ya
            # lo llama en cada navegación — el contador del sidebar no necesita
            # endpoint propio ni polling. La mesada se aplica aquí (perezosa, sin
            # cron): entrar al dashboard es lo que la dispara.
            if plans.has(plan, "quoting"):
                await db.refill_credits(user["tenant_id"])
                c = await db.query_one(
                    "SELECT credits, monthly_credits FROM tenants WHERE id = %s",
                    (user["tenant_id"],),
                )
                creditos = {"credits": c["credits"], "monthly_credits": c["monthly_credits"]}
    fila = await db.query_one("SELECT operadores FROM users WHERE email = %s", (user["email"],))
    return {
        "email": user["email"],
        "role": user["role"],
        "tenant": tenant,
        "plan": plan,
        # M6: PLAN_FEATURES es la única fuente — más "online" (M14), que se prende por
        # tenant y no por plan.
        "features": plans.features_for(plan) + (["online"] if online else [])
                    + (["sin_precios"] if sin_precios else []),  # recordatorios del panel
        # Las personas que usan este correo (tiendas con una sola cuenta): el selector del sidebar.
        "operadores": fila["operadores"] if fila else [],
        **creditos,
    }


@app.post("/api/me/operadores")
async def agregar_operador(body: team_routes.OperadorIn, user: dict = Depends(auth.current_user)):
    """Agrega un nombre a la lista del propio correo (cualquier rol). Repetido = no hace nada.
    Renombrar y borrar es del admin, en Equipo (team_routes)."""
    row = await db.query_one(
        "UPDATE users SET operadores = CASE WHEN %(n)s = ANY(operadores) THEN operadores"
        "                                   ELSE array_append(operadores, %(n)s) END"
        " WHERE email = %(e)s RETURNING operadores",
        {"n": body.nombre, "e": user["email"]},
    )
    return {"operadores": row["operadores"]}


# --- Chat del cliente final — público, resuelto por token (M2) ---
# El qr_token es UNIQUE y hay uno por sucursal, así que basta para identificar la
# tienda. El asistente en línea (M14) entra por la raíz del subdominio, sin token:
# /public/config lo resuelve por `slug` y le regresa su token a chat.html, que de
# ahí en adelante usa el token igual que una sucursal.
async def _limite_alcanzado(store) -> bool:
    """M14: el en línea se corta al llegar a tenants.online_conv_limit (las sucursales
    solo cuentan, ver usage_routes)."""
    limite = store.online.get("conv_limit") if store.channel == "online" else None
    return bool(limite) and await db.online_conversations(store.id) >= limite


@app.get("/public/config")
async def public_config(t: str | None = None, slug: str | None = None, c: str | None = None,
                        s: str | None = Query(None, max_length=64)):
    if t:
        store, suspended = await db.load_store_by_token(t)
    elif slug:
        store, suspended = await db.load_store_by_slug(slug.lower())
    else:
        raise HTTPException(404, "tienda no encontrada")
    if suspended or (store is not None and await _limite_alcanzado(store)):
        # M9: tenant suspendido — distinto de token inválido, chat.html lo muestra
        # con su propio mensaje en vez de "enlace no válido".
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    if s:
        # Escaneo (/superadmin/estadisticas): chat.html manda su session_id al abrir. Las vistas
        # previas de links (WhatsApp) no corren JS, así que no cuentan.
        await _event_logger(store.id, s)("scan")
    b = store.brand
    return {
        "name": store.name,
        "logo": b.get("logo") or "",
        "slogan": b.get("slogan") or "",  # tarjeta de bienvenida de chat.html; "" -> sin línea
        "accent": b["accent"],
        "navbarBg": b["navbar_bg"],
        "navbarText": b["navbar_text"],
        "photos": store.photos,  # M12: el plan trae `chat_photos` -> chat.html muestra el botón
        "subtitle": store.welcome_subtitle,  # "" -> chat.html usa su subtítulo por default
        "payLink": store.pay_link,  # tienda con llave de NetPay -> «Pagar ahora con tarjeta»
        "sinPrecios": store.sin_precios,  # prototipo Américas: sin montos ni cupones en el chat
        "invoice": store.invoice,  # el admin prendió las facturas -> el carrito pregunta por factura
        "orders": store.orders,  # false -> sucursal que solo responde: sin Agregar, carrito ni cupón
        # M14: el token con el que sigue el chat (el en línea llega por slug) y su configuración.
        "token": t or store.online["token"],
        "channel": store.channel,
        "lang": agent._idioma(store),  # idioma de la interfaz de chat.html, el mismo del asistente
        "online": _online_publico(store.online, store.sin_precios),
        # M15: la campaña del link (<slug>.altavision.ai/<c>) o null — una desconocida o
        # vencida abre el chat normal.
        "campaign": await campaigns_routes.cargar(store, c),
    }


# Lo que el chat no recibe con precios escondidos: montos y plazos los da el vendedor.
_ONLINE_SIN_PRECIOS = ("shipping_cost", "free_shipping_from", "pickup_days", "shipping_days")


def _online_publico(online: dict, sin_precios: bool = False) -> dict | None:
    """Lo que chat.html necesita para el carrito en línea. Sin conv_limit (es del negocio)."""
    if not online:
        return None
    fuera = ("conv_limit", "token") + (_ONLINE_SIN_PRECIOS if sin_precios else ())
    return {k: v for k, v in online.items() if k not in fuera}


def _historial_inicial(store):
    # Primer mensaje de la sesión: prefill del saludo como turno de assistant ya
    # "dicho". La API exige messages[0] == "user" — el trigger solo cumple esa
    # regla, nunca se le muestra al cliente.
    return [
        {"role": "user", "content": "(customer opened the chat)"},
        {"role": "assistant", "content": [{"type": "text", "text": agent.make_greeting(store)}]},
    ]


@dataclass
class Session:
    historial: list
    store_id: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_seen: float = field(default_factory=time.monotonic)


# ponytail: dict EN PROCESO — se pierde en cada restart/redeploy y NO tolera
# multi-instancia. Moverlo a Redis/Postgres es precondición de escalar a 2+
# instancias de Railway, no una optimización (ver PLAN-DASHBOARD.md).
SESSIONS: dict[str, Session] = {}


def get_session(session_id, store):
    now = time.monotonic()
    # ponytail: barrido inline O(n) por request — cierra la fuga de memoria de
    # MC.2. Hoy son decenas de sesiones vivas; si llegan a miles, heap o Redis.
    for sid, s in list(SESSIONS.items()):
        if now - s.last_seen > SESSION_TTL and not s.lock.locked():
            del SESSIONS[sid]
    sess = SESSIONS.get(session_id)
    if sess is None:
        sess = SESSIONS[session_id] = Session(
            historial=_historial_inicial(store), store_id=store.id
        )
    sess.last_seen = now
    return sess


def _event_logger(store_id, session_id):
    """Callback async que agent.responder_stream usa para poblar `events` (M2,
    punto 6). Un fallo de logging no debe tumbar el turno del cliente."""

    async def log_event(kind, query=None, results_count=None, skus=None):
        try:
            await db.insert_event(store_id, session_id, kind, query, results_count, skus)
        except Exception:
            log.exception("no se pudo registrar evento %s (sesión %s)", kind, session_id)

    return log_event


def _image_persister(store_ids):
    """Callback async que agent.show_product_card usa (vía tool_funcs) para
    guardar en la DB una imagen recién encontrada por búsqueda perezosa. Mismo
    patrón que _event_logger: un fallo al guardar no debe tumbar el turno del
    cliente -- la imagen simplemente se buscará otra vez la próxima."""
    async def persist_image(sku, url):
        try:
            await db.update_catalog_image(store_ids, sku, url)
        except Exception:
            log.exception("no se pudo guardar la imagen de %s (tiendas %s)", sku, store_ids)

    return persist_image


def _order_finder(store_id, session_id):
    """Callback async que `responder(orden)` del asistente usa para decir el número real
    de la orden de esta sesión. Mismo patrón que _event_logger: si la DB falla, el
    asistente contesta como si no hubiera orden en vez de tumbar el turno."""
    async def buscar_orden():
        try:
            return await db.last_order_for_session(store_id, session_id)
        except Exception:
            log.exception("no se pudo leer la orden de la sesión %s", session_id)
            return None

    return buscar_orden


def _fichas_finder(store_id):
    """Callback async que agent.consultar_fichas usa para leer las páginas de las fichas en
    PDF de la tienda. A diferencia de buscar_orden, un fallo de la DB sí llega al modelo como
    error del tool: así manda al vendedor sin ficha en vez de creer que no hay nada."""
    async def buscar_fichas(texto, documento_id=None, **extra):  # extra: frase, productos
        return await db.buscar_fichas(store_id, texto, documento_id, **extra)

    return buscar_fichas


def _fact_persister(store_id):
    """Callback async que agent.guardar_ficha usa (vía tool_funcs) para guardar
    en la DB un dato recién investigado en internet. Mismo patrón que
    _image_persister: un fallo al guardar no tumba el turno del cliente -- el
    dato simplemente se vuelve a investigar la próxima vez que haga falta."""
    async def persist_fact(sku, clave, valor, fuente):
        try:
            await db.upsert_product_fact(store_id, sku, clave, valor, fuente)
        except Exception:
            log.exception("no se pudo guardar la ficha %s de %s (tienda %s)", clave, sku, store_id)

    return persist_fact


async def procesar_turno(session_id, mensaje, store, log_event=None, persist_image=None, image=None,
                         persist_fact=None, buscar_orden=None, buscar_fichas=None):
    """Serializa el turno contra su sesión y persiste el historial. Async
    generator de dicts listos para SSE: {"status": ...} en vivo, y
    {"messages", "cards", "suggestions"} al cerrar — "messages" es una lista de
    burbujas (plantillas de agent.TOOLS_FINALES o la frase de las cards), no un solo string.

    `image` (M12): dict `{media_type, data}` ya validado por chat_endpoint, o
    None. Se le pasa tal cual a agent.responder_stream — no se persiste aquí.

    El lock se toma AQUÍ, no en chat_endpoint: StreamingResponse corre el
    generador de forma perezosa (MC.2)."""
    sess = get_session(session_id, store)
    if sess.lock.locked():
        yield {"status": "Espera, sigo con lo anterior…"}
    async with sess.lock:
        # Costo del turno (costos.py): cada llamada que cuesta anota aquí; se guarda al final,
        # también si venció el deadline (lo gastado se gastó igual).
        filas = []
        costos.TURNO.set(filas)
        try:
            async with asyncio.timeout(TURN_DEADLINE):
                async for paso in agent.responder_stream(
                    sess.historial, mensaje, store, log_event, persist_image, image,
                    persist_fact=persist_fact, buscar_orden=buscar_orden, buscar_fichas=buscar_fichas,
                ):
                    if isinstance(paso, str):
                        yield {"status": paso}
                        continue
                    sess.historial = _historial_inicial(store) if paso.get("reset") else paso["historial"]
                    sess.last_seen = time.monotonic()
                    yield {"messages": paso["messages"], "cards": paso["cards"],
                           "suggestions": paso.get("suggestions", []), "guia": paso.get("guia"),
                           "despues": paso.get("despues", [])}
        except TimeoutError:
            # Venció el deadline: no se toca sess.historial (invariante de MC.3).
            log.warning("turno excedió %ss (sesión %s)", TURN_DEADLINE, session_id)
            yield {"messages": ["Esto está tardando más de lo normal. ¿Me repites la pregunta?"
                                if agent._idioma(store) == "es" else
                                "This is taking longer than usual. Could you ask again?"],
                   "cards": [], "suggestions": []}
        finally:
            if filas:
                try:
                    await db.insert_costos(store.id, session_id, filas)
                except Exception:
                    log.exception("no se pudo guardar el costo del turno (sesión %s)", session_id)


# M12: fotos del cliente en el chat — solo planes con `chat_photos` (plans.py).
# No se guardan (ver CLAUDE.md): viven en la sesión en memoria y se descartan
# con el TTL como el resto del historial.
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_B64 = 2_000_000  # bytes de la base64 tal cual llega; chat.html ya la reduce a ~1024px


class ChatImage(BaseModel):
    media_type: str
    data: str  # base64, sin el prefijo data:...;base64,


class ChatRequest(BaseModel):
    session_id: str
    message: str = ""  # puede venir vacío si el turno es solo una foto
    token: str        # M2: identifica la sucursal (stores.qr_token)
    image: ChatImage | None = None
    campaign: str | None = None  # M15: el slug de la campaña con la que se abrió el chat en línea


@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    store, suspended = await db.load_store_by_token(req.token)
    if suspended:
        # M9: status='suspendido' -> 403, no el mismo 404 que un token borrado.
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    if req.session_id not in SESSIONS and await _limite_alcanzado(store):
        # Solo corta conversaciones nuevas: la que ya iba termina aunque cruce el límite.
        raise HTTPException(403, "Servicio no disponible")
    image = None
    if req.image:
        if not store.photos:
            raise HTTPException(403, "Este plan no incluye fotos en el chat")
        if req.image.media_type not in ALLOWED_IMAGE_TYPES:
            raise HTTPException(400, "Formato de imagen no soportado")
        if len(req.image.data) > MAX_IMAGE_B64:
            raise HTTPException(400, "Imagen demasiado grande")
        image = {"media_type": req.image.media_type, "data": req.image.data}
    # M15: con campaña, el agente la ve en su propio bloque del system prompt
    # (agent.build_campaign). La sesión nueva se marca con un evento `campaign` para los
    # resultados por campaña (campaigns_routes.list_campaigns).
    log_event = _event_logger(store.id, req.session_id)
    if campana := await campaigns_routes.cargar(store, req.campaign):
        if req.session_id not in SESSIONS:
            await log_event("campaign", query=campana["id"])
        store = replace(store, campaign=campana)
    persist_image = _image_persister(store.catalog_ids or [store.id])
    persist_fact = _fact_persister(store.id)
    buscar_orden = _order_finder(store.id, req.session_id)
    buscar_fichas = _fichas_finder(store.id)

    async def eventos():
        async for paso in procesar_turno(req.session_id, req.message, store, log_event, persist_image, image,
                                         persist_fact, buscar_orden, buscar_fichas):
            yield f"data: {json.dumps(paso, ensure_ascii=False)}\n\n"

    return StreamingResponse(eventos(), media_type="text/event-stream")
