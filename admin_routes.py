"""CRUD de superadmin — crear tenant, tienda, usuario. M1 de PLAN-DASHBOARD.md.

Solo el CRUD que desbloquea M2-M9. La vista completa de superadmin (editar plan,
fechas de pago, suspender, analítica cruzada) es M9 — no va aquí.

Todo el router cuelga de require_superadmin: el tenant nunca viene del request,
y estas rutas solo las toca altavision.
"""
import base64
import secrets
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import analytics_routes
import auth
import db
import plans

router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_superadmin)])

PLANS = set(plans.PLAN_FEATURES)  # única fuente de verdad: plans.py (M6)
ROLES = {"admin", "user", "superadmin"}  # "user" = empleado, tablero de órdenes


def _qr_token() -> str:
    # 8 chars base32 (a-z2-7). Opaco a propósito: es lo que deja rotarlo después
    # (POST .../rotate-token en M4) matando los carteles viejos — un nombre
    # adivinable no se podría rotar, y no se puede agregar sobre papel ya impreso.
    return base64.b32encode(secrets.token_bytes(5)).decode().lower()


class TenantIn(BaseModel):
    name: str = Field(min_length=1)
    slug: str = Field(min_length=1, pattern=r"^[a-z0-9-]+$")  # va en <slug>.altavision.ai
    plan: str = "esencial"


class StoreIn(BaseModel):
    name: str = Field(min_length=1)
    location: str | None = None
    language: str = "Spanish (México)"
    store_map: str | None = None
    # Q0b — qué es el negocio, en prosa. La leen los DOS agentes; el superadmin la
    # siembra en el onboarding y el admin la edita después (PUT /api/stores/{sid}/profile).
    description: str | None = Field(None, max_length=2000)


class AssistantSettingsIn(BaseModel):
    # Mismo porqué de topes que StoreProfileIn (catalog_routes.py): texto libre
    # que se concatena al prompt en cada request. None/"" limpia el campo.
    special_request: str | None = Field(None, max_length=2000)


class UserIn(BaseModel):
    email: str = Field(min_length=3)
    role: str
    tenant_id: str | None = None
    # A qué tienda(s) del tenant ve este usuario — de ahí sale el idioma del
    # invite de Auth0 (el idioma vive por tienda, ver schema/007_user_stores.sql).
    store_ids: list[str] = []
    # Ve todas las tiendas del tenant, también las futuras (trigger en 024).
    all_stores: bool = False


class UserStoresIn(BaseModel):
    all_stores: bool = False
    store_ids: list[str] = []


class PlanIn(BaseModel):
    plan: str  # M6


class PaymentIn(BaseModel):
    # M9: fechas de pago, registro manual (sin Stripe). None limpia el campo.
    last_payment_at: date | None = None
    next_due_at: date | None = None


class StatusIn(BaseModel):
    status: str  # M9: activo | suspendido


class OnlineIn(BaseModel):
    """M14: el asistente en línea es producto aparte — se prende por tenant, no por plan.
    conv_limit: conversaciones al mes; al llegar, el chat en línea se corta. None = sin límite."""
    enabled: bool
    conv_limit: int | None = Field(None, ge=1, le=1_000_000)


class SinPreciosIn(BaseModel):
    enabled: bool


class CreditsIn(BaseModel):
    """Créditos de cotización. Semántica de SET, no de delta: la pantalla muestra un
    número y un botón Guardar, no un "+5". monthly_credits=None APAGA la mesada —
    ese es el requisito de cuenta demo (X créditos que nunca se recargan), y por eso
    es un campo nullable y no un booleano aparte."""
    credits: int = Field(ge=0, le=100_000)
    monthly_credits: int | None = Field(None, ge=1, le=100_000)


STATUSES = {"activo", "suspendido"}


@router.get("/tenants")
async def list_tenants():
    # M9: + store_count — la tabla de /superadmin necesita "# tiendas" sin un
    # segundo roundtrip por tenant.
    rows = await db.query(
        "SELECT t.id, t.name, t.slug, t.plan, t.status, t.last_payment_at, t.next_due_at,"
        " t.created_at, t.credits, t.monthly_credits, t.online_enabled,"
        " (SELECT count(*) FROM stores s WHERE s.tenant_id = t.id AND s.kind = 'tienda') AS store_count"
        " FROM tenants t ORDER BY t.created_at DESC"
    )
    # Q2: features por producto — la tarjeta decide qué mostrar (subdominio, %
    # de uso vs créditos) por FEATURE, no por nombre de plan.
    for r in rows:
        r["features"] = plans.features_for(r["plan"])
    return rows


@router.post("/tenants", status_code=201)
async def create_tenant(body: TenantIn):
    if body.plan not in PLANS:
        raise HTTPException(422, f"plan inválido: {body.plan}")
    row = await db.query_one(
        "INSERT INTO tenants (name, slug, plan) VALUES (%s, %s, %s)"
        " ON CONFLICT (slug) DO NOTHING RETURNING *",
        (body.name, body.slug, body.plan),
    )
    if row is None:
        raise HTTPException(409, f"el slug '{body.slug}' ya existe")
    return row


@router.get("/tenants/{tid}")
async def get_tenant(tid: str):
    tenant = await db.query_one("SELECT * FROM tenants WHERE id = %s", (tid,))
    if tenant is None:
        raise HTTPException(404, "tenant no encontrado")
    tenant["users"] = await db.query(
        "SELECT u.email, u.role, u.auth0_sub, u.created_at, u.all_stores,"
        " coalesce(array_agg(s.name) FILTER (WHERE s.id IS NOT NULL), '{}') AS store_names,"
        " coalesce(array_agg(s.id::text) FILTER (WHERE s.id IS NOT NULL), '{}') AS store_ids"
        " FROM users u"
        " LEFT JOIN user_stores us ON us.user_email = u.email"
        " LEFT JOIN stores s ON s.id = us.store_id"
        " WHERE u.tenant_id = %s"
        " GROUP BY u.email, u.role, u.auth0_sub, u.created_at, u.all_stores"
        " ORDER BY u.created_at",
        (tid,),
    )
    # Q2: el detalle de superadmin gatea secciones enteras (QR, mapa de pasillos,
    # links de Analítica/QRs) por PRODUCTO, no por nombre de plan — mismo criterio
    # que /api/me. Sin esto, /superadmin/[tid] no tiene forma de saber si el tenant
    # trae el asistente o quoting.
    tenant["features"] = plans.features_for(tenant["plan"])
    # M14: la fila del asistente en línea (None si nunca se ha prendido) + su consumo del mes.
    tenant["online"] = await db.query_one(
        "SELECT s.id, s.qr_token,"
        " (SELECT count(DISTINCT e.session_id) FROM events e WHERE e.store_id = s.id"
        "   AND e.kind = 'user_message' AND e.ts >= date_trunc('month', now())) AS conversaciones"
        " FROM stores s WHERE s.tenant_id = %s AND s.kind = 'online'",
        (tid,),
    )
    tenant.pop("netpay_secret", None)  # SELECT * trae la llave cifrada: no sale del backend
    return tenant


@router.put("/tenants/{tid}/sin-precios")
async def set_sin_precios(tid: str, body: SinPreciosIn):
    """Prototipo Américas: el chat de este cliente deja de enseñar precios y de cobrar, y sus
    pedidos en línea los confirma un vendedor. Llega al chat en <=60s (caché de la tienda)."""
    tenant = await db.query_one(
        "UPDATE tenants SET sin_precios = %s WHERE id = %s RETURNING id, name, sin_precios", (body.enabled, tid)
    )
    if tenant is None:
        raise HTTPException(404, "tenant no encontrado")
    return tenant


@router.put("/tenants/{tid}/online")
async def set_online(tid: str, body: OnlineIn):
    """M14: prende/apaga el asistente en línea y fija su límite. Al prenderlo por primera
    vez crea su fila en `stores` (kind='online'); apagarlo NO la borra — sus pedidos,
    catálogo y configuración siguen ahí para cuando se vuelva a prender. El chat deja de
    responder (403) en <=60s por el caché de load_store_by_token."""
    tenant = await db.query_one(
        "UPDATE tenants SET online_enabled = %s, online_conv_limit = %s WHERE id = %s"
        " RETURNING id, name, online_enabled, online_conv_limit",
        (body.enabled, body.conv_limit, tid),
    )
    if tenant is None:
        raise HTTPException(404, "tenant no encontrado")
    if body.enabled:
        # ON CONFLICT contra el índice único parcial: una sola fila online por tenant.
        await db.execute(
            "INSERT INTO stores (tenant_id, name, kind, qr_token) VALUES (%s, %s, 'online', %s)"
            " ON CONFLICT (tenant_id) WHERE kind = 'online' DO NOTHING",
            (tid, f"{tenant['name']} en línea", _qr_token()),
        )
    return tenant


@router.get("/tenants/{tid}/stores")
async def list_stores(tid: str):
    # M9: + item_count — alimenta la vista de lectura del catálogo por tienda en
    # /superadmin/{tid} sin reimplementar catalog_routes.
    return await db.query(
        "SELECT s.id, s.name, s.kind, s.location, s.language, s.qr_token, s.store_map,"
        " s.description, s.special_request, s.welcome_subtitle, s.timezone,"
        " s.catalog_source, s.catalog_updated_at, s.created_at,"
        " (SELECT count(*) FROM catalog_items c WHERE c.store_id = s.id) AS item_count"
        " FROM stores s WHERE s.tenant_id = %s ORDER BY s.kind = 'online', s.created_at",
        (tid,),
    )


@router.post("/tenants/{tid}/stores", status_code=201)
async def create_store(tid: str, body: StoreIn):
    tenant = await db.query_one("SELECT plan FROM tenants WHERE id = %s", (tid,))
    if tenant is None:
        raise HTTPException(404, "tenant no encontrado")
    # M6: gating real, no decorativo — el límite de tiendas por plan se enforcea
    # aquí, no solo se esconde en el frontend.
    max_stores = plans.PLAN_FEATURES[tenant["plan"]]["max_stores"]
    if max_stores is not None:
        # La fila del en línea (M14) no es una sucursal: no cuenta contra el plan.
        count = await db.query_one(
            "SELECT count(*) AS n FROM stores WHERE tenant_id = %s AND kind = 'tienda'", (tid,)
        )
        if count["n"] >= max_stores:
            raise HTTPException(
                403,
                f"el plan {tenant['plan']} permite hasta {max_stores} tienda(s) —"
                " sube de plan para agregar otra",
            )
    # qr_token se genera solo, no se pide (ver contrato de M1). UNIQUE choca ~nunca
    # con 40 bits de entropía; si chocara, el INSERT tira IntegrityError -> 500 y
    # el operador reintenta. No vale la pena un retry loop.
    return await db.query_one(
        "INSERT INTO stores (tenant_id, name, location, language, store_map,"
        " description, qr_token) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (tid, body.name, body.location, body.language, body.store_map,
         body.description, _qr_token()),
    )


@router.get("/stores")
async def all_stores():
    # Lista plana de todas las sucursales + slug y colores de marca del tenant.
    # La usa /superadmin/qr: el QR y los assets son función pura de estos campos,
    # no hay endpoint que "genere" ni guarde nada (M4).
    rows = await db.query(
        "SELECT s.id, s.name, s.qr_token, t.name AS tenant_name, t.slug AS tenant_slug, t.plan,"
        "       t.brand_logo_url, t.brand_accent, t.brand_navbar_bg,"
        "       COALESCE((SELECT json_agg(json_build_object("
        "         'id', a.id, 'kind', a.kind, 'label', a.label,"
        "         'url', a.url, 'created_at', a.created_at)"
        "         ORDER BY a.created_at DESC)"
        "        FROM store_assets a WHERE a.store_id = s.id), '[]') AS assets"
        "  FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.kind = 'tienda'"  # el en línea (M14) no lleva QR: su link es la raíz del subdominio
        " ORDER BY t.name, s.created_at"
    )
    # Un tenant de quoting no compró el asistente: su qr_token existe (se genera
    # al crear cualquier tienda, ver create_store) pero /chat lo rechaza
    # (db.load_store_by_token). Imprimir un cartel que apunta a un 403 es peor
    # que no listarlo — se filtra aquí en vez de en el frontend.
    return [r for r in rows if plans.has(r["plan"], "assistant")]


@router.post("/stores/{sid}/rotate-token")
async def rotate_token(sid: str):
    # Regenera qr_token: el cartel viejo y toda copia en historiales ajenos dejan
    # de resolver. El caché de load_store_by_token expira solo (TTL 60s) — sin
    # invalidación explícita, igual que el resto del proyecto.
    row = await db.query_one(
        "UPDATE stores SET qr_token = %s WHERE id = %s RETURNING id, name, qr_token",
        (_qr_token(), sid),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    return row


@router.put("/stores/{sid}/assistant")
async def update_assistant_settings(sid: str, body: AssistantSettingsIn):
    # Solo superadmin (todo este router). Tarda hasta 60s en llegar al chat: el
    # caché de load_store_by_token no se invalida, igual que el perfil y la marca.
    # El texto de bienvenida ya no va aquí: lo edita también el admin en el perfil de la
    # tienda (catalog_routes.update_profile).
    row = await db.query_one(
        "UPDATE stores SET special_request = %s WHERE id = %s RETURNING id, special_request",
        ((body.special_request or "").strip() or None, sid),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    return row


@router.get("/stores/{sid}/fichas")
async def list_fichas(sid: str, q: str | None = None):
    # Fichas de producto (ver <product_facts> en agent.py): lo que el asistente
    # investigó en internet por sku+clave. Solo lectura de superadmin -- ver
    # CLAUDE.md, "Fichas de producto" (decisión: nadie más las ve).
    return await db.list_product_facts(sid, q)


@router.delete("/stores/{sid}/fichas/{sku}/{clave}")
async def delete_ficha(sid: str, sku: str, clave: str):
    # El superadmin borra un dato mal investigado -- el asistente lo vuelve a
    # buscar la próxima vez que lo necesite (misma búsqueda perezosa).
    borrados = await db.delete_product_fact(sid, sku, clave)
    if not borrados:
        raise HTTPException(404, "ficha no encontrada")
    return {"ok": True}


async def _assign_stores(email, tenant_id, all_stores, store_ids):
    """Guarda el flag all_stores y reemplaza user_stores (todas las tiendas actuales
    si el flag está prendido; las futuras las agrega el trigger de 024)."""
    await db.execute(
        "UPDATE users SET all_stores = %s WHERE email = %s AND tenant_id = %s",
        (all_stores, email, tenant_id),
    )
    if all_stores:
        rows = await db.query("SELECT id FROM stores WHERE tenant_id = %s", (tenant_id,))
        store_ids = [str(r["id"]) for r in rows]
    return await db.set_user_stores(email, store_ids, tenant_id)


@router.post("/users", status_code=201)
async def create_user(body: UserIn):
    if body.role not in ROLES:
        raise HTTPException(422, f"rol inválido: {body.role}")
    if body.role in ("admin", "user") and not body.tenant_id:
        raise HTTPException(422, f"un {body.role} necesita tenant_id")
    if body.role in ("admin", "user") and not body.store_ids and not body.all_stores:
        raise HTTPException(422, f"un {body.role} necesita al menos una tienda")
    email = body.email.strip().lower()
    if body.tenant_id:
        tenant = await db.query_one("SELECT plan FROM tenants WHERE id = %s", (body.tenant_id,))
        if tenant is None:
            raise HTTPException(404, "tenant no encontrado")
        # M6: límite de usuarios admin por plan, enforceado aquí (no solo en la UI).
        if body.role == "admin":
            max_users = plans.PLAN_FEATURES[tenant["plan"]]["max_admin_users"]
            if max_users is not None:
                count = await db.query_one(
                    "SELECT count(*) AS n FROM users WHERE tenant_id = %s AND role = 'admin'",
                    (body.tenant_id,),
                )
                if count["n"] >= max_users:
                    raise HTTPException(
                        403,
                        f"el plan {tenant['plan']} permite hasta {max_users} usuario(s)"
                        " admin — sube de plan para agregar otro",
                    )
    row = await db.query_one(
        "INSERT INTO users (email, role, tenant_id) VALUES (%s, %s, %s)"
        " ON CONFLICT (email) DO NOTHING RETURNING email, role, tenant_id, created_at",
        (email, body.role, body.tenant_id),
    )
    if row is None:
        # Ya pre-autorizado. Mismo rol/tenant -> reintentar el invite es lo que se
        # espera (p. ej. se creó antes de que Auth0 estuviera cableado y el correo
        # nunca salió). Rol/tenant distinto -> ahí sí es un choque real.
        existing = await db.query_one(
            "SELECT email, role, tenant_id, created_at FROM users WHERE email = %s", (email,)
        )
        existing_tid = str(existing["tenant_id"]) if existing["tenant_id"] else None
        if existing["role"] != body.role or existing_tid != body.tenant_id:
            raise HTTPException(409, f"el email '{email}' ya está registrado con otro rol/tenant")
        row = existing
    # Tiendas asignadas: de ahí sale el idioma del invite (ya no de "la primera
    # tienda del tenant" — el usuario ahora dice explícitamente a cuáles ve).
    # Un admin con tiendas en varios idiomas manda por mayoría; empate -> español.
    locale = "es"
    if body.tenant_id:
        assigned = await _assign_stores(email, body.tenant_id, body.all_stores, body.store_ids)
        en_count = sum(1 for s in assigned if s["language"].startswith("English"))
        if en_count > len(assigned) - en_count:
            locale = "en"
    # La pre-autorización (arriba) ya es lo que importa para el 403 de auth.py —
    # si el correo de Auth0 falla no se deshace el INSERT, solo se reporta.
    row["auth0_invite"] = await auth.invite_user(email, locale)
    return row


@router.put("/tenants/{tid}/users/{email}/stores")
async def update_user_stores(tid: str, email: str, body: UserStoresIn):
    email = email.strip().lower()
    user = await db.query_one(
        "SELECT role FROM users WHERE email = %s AND tenant_id = %s", (email, tid)
    )
    if user is None:
        raise HTTPException(404, "usuario no encontrado")
    if not body.all_stores and not body.store_ids:
        raise HTTPException(422, "elige al menos una tienda")
    assigned = await _assign_stores(email, tid, body.all_stores, body.store_ids)
    return {"stores": len(assigned)}


@router.delete("/tenants/{tid}/users/{email}", status_code=204)
async def delete_user(tid: str, email: str):
    # Atado al tenant: desde la pantalla de un tenant no se borra a un superadmin
    # ni a alguien de otro. Base y Auth0 juntas o nada (ver auth.delete_user).
    if not await auth.delete_user(email, tid):
        raise HTTPException(404, "usuario no encontrado")


@router.put("/tenants/{tid}/plan")
async def update_plan(tid: str, body: PlanIn):
    # M6: solo el superadmin cambia el plan (el router entero cuelga de
    # require_superadmin) — el admin únicamente lo ve en /api/me.
    if body.plan not in PLANS:
        raise HTTPException(422, f"plan inválido: {body.plan}")
    row = await db.query_one(
        "UPDATE tenants SET plan = %s WHERE id = %s RETURNING id, name, plan", (body.plan, tid)
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.put("/tenants/{tid}/payment")
async def update_payment(tid: str, body: PaymentIn):
    # M9: registro manual de pagos (sin Stripe, decisión tomada) — last_payment_at /
    # next_due_at son las dos únicas fechas del contrato; el badge de "vencido" en
    # la tabla de tenants se calcula en el frontend contra next_due_at < hoy.
    row = await db.query_one(
        "UPDATE tenants SET last_payment_at = %s, next_due_at = %s WHERE id = %s"
        " RETURNING id, name, last_payment_at, next_due_at",
        (body.last_payment_at, body.next_due_at, tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.put("/tenants/{tid}/credits")
async def update_credits(tid: str, body: CreditsIn):
    """Saldo de créditos de cotización + mesada mensual. Solo superadmin (todo el
    router cuelga de require_superadmin) — el admin únicamente lo VE, en /api/me y
    en el contador del sidebar.

    monthly_credits llega como null para apagar la mesada: cuenta demo con X
    créditos fijos. No hay un flag aparte porque "sin mesada" y "mesada de N" son
    el mismo campo con y sin valor."""
    row = await db.query_one(
        "UPDATE tenants SET credits = %s, monthly_credits = %s WHERE id = %s"
        " RETURNING id, name, credits, monthly_credits, credits_refilled_on",
        (body.credits, body.monthly_credits, tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.put("/tenants/{tid}/status")
async def update_status(tid: str, body: StatusIn):
    # M9: suspender/reactivar. db.load_store_by_token (M2) ya distingue "tienda
    # inexistente" (404) de "tenant suspendido" (403 explícito) — este endpoint
    # solo cambia el flag que ese chequeo lee, con el mismo TTL de 60s de siempre.
    if body.status not in STATUSES:
        raise HTTPException(422, f"status inválido: {body.status}")
    row = await db.query_one(
        "UPDATE tenants SET status = %s WHERE id = %s RETURNING id, name, status",
        (body.status, tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.get("/costos")
async def costos_por_conversacion(from_: str | None = Query(None, alias="from"), to: str | None = None):
    """Cuánto costó cada conversación del chat (Claude + SerpAPI + Voyage), de `api_costos`
    (ver costos.py). Resumen del periodo y las 100 conversaciones más caras. `sonnet` es la parte de
    `claude` que se fue en Sonnet (las llamadas que leen fichas, agent.MODELO_FICHAS)."""
    # Todas las tiendas juntas: el rango en hora del centro de México.
    from_d, to_d = analytics_routes._parse_range(from_, to, ZoneInfo("America/Mexico_City"))
    # ponytail: agrupa todas las conversaciones del periodo y suma en Python; con decenas de
    # miles por periodo, sacar el resumen con su propia query.
    filas = await db.query(
        "SELECT c.session_id, s.name AS store, t.name AS tenant, min(c.ts) AS inicio,"
        "       coalesce(sum(c.usd) FILTER (WHERE c.proveedor = 'claude'), 0)::float AS claude,"
        "       coalesce(sum(c.usd) FILTER (WHERE c.proveedor = 'claude'"
        "                                     AND c.detalle->>'modelo' LIKE 'claude-sonnet%%'), 0)::float AS sonnet,"
        "       coalesce(sum(c.usd) FILTER (WHERE c.proveedor = 'serpapi'), 0)::float AS serpapi,"
        "       coalesce(sum(c.usd) FILTER (WHERE c.proveedor = 'voyage'), 0)::float AS voyage,"
        "       sum(c.usd)::float AS total"
        "  FROM api_costos c JOIN stores s ON s.id = c.store_id JOIN tenants t ON t.id = s.tenant_id"
        " WHERE c.ts >= %s AND c.ts < %s"
        " GROUP BY c.session_id, s.name, t.name ORDER BY total DESC",
        (from_d, to_d + timedelta(days=1)),
    )
    total = sum(f["total"] for f in filas)
    return {
        "from": from_d, "to": to_d,
        "resumen": {
            "conversaciones": len(filas),
            "total": total,
            "promedio": total / len(filas) if filas else 0,
            **{p: sum(f[p] for f in filas) for p in ("claude", "sonnet", "serpapi", "voyage")},
        },
        "conversaciones": filas[:100],
    }


def resumir(sesiones: list[dict]) -> dict:
    """Embudo de /superadmin/estadisticas a partir de una fila por sesión (ver estadisticas).
    Compró = tiene una orden completada. Ticket de los que no compraron: el total de su orden si
    la mandaron (y la tienda no la completó); si no, lo que traían en el carrito."""
    escanearon = [x for x in sesiones if x["escaneo"]]
    compraron = [x for x in sesiones if x["comprado"] is not None]
    no_compraron = [x for x in sesiones if (x["carrito"] or x["pedido"] is not None)
                    and x["comprado"] is None]
    tickets_no = [x["pedido"] if x["pedido"] is not None else (x["valor"] or 0) for x in no_compraron]
    return {
        "escanearon": len(escanearon),
        "se_quedaron": sum(1 for x in escanearon if x["escribio"]),
        "no_se_quedaron": sum(1 for x in escanearon if not x["escribio"]),
        "vendedor": sum(1 for x in sesiones if x["vendedor"]),
        "carrito": len(compraron) + len(no_compraron),
        "compraron": len(compraron),
        "no_compraron": len(no_compraron),
        "ticket_compraron": sum(x["comprado"] for x in compraron) / len(compraron) if compraron else None,
        "ticket_no_compraron": sum(tickets_no) / len(tickets_no) if tickets_no else None,
    }


@router.get("/estadisticas")
async def estadisticas(from_: str | None = Query(None, alias="from"), to: str | None = None):
    """Todos los tenants: escanearon / se quedaron, mandados al vendedor, carritos, compras y
    tickets promedio. Una sesión = una carga de chat.html (escaneo del QR o link)."""
    zona = ZoneInfo("America/Mexico_City")
    from_d, to_d = analytics_routes._parse_range(from_, to, zona)
    lo = datetime.combine(from_d, time(), zona)
    hi = datetime.combine(to_d + timedelta(days=1), time(), zona)
    # Cantidad en el carrito: el último evento de cada sku en la sesión (add_to_cart o cart_qty
    # con +/-); los de antes de que chat.html mandara la cantidad cuentan 1 pieza. Precio: el del
    # catálogo de esa tienda, o si no lo tiene (en línea con catálogo prestado) el de otra del tenant.
    # ponytail: una fila por sesión y se suma en Python, igual que /costos; con decenas de miles
    # de sesiones por periodo, agrupar en SQL.
    filas = await db.query(
        "WITH ev AS ("
        "  SELECT store_id, session_id,"
        "         bool_or(kind = 'scan') AS escaneo, bool_or(kind = 'user_message') AS escribio,"
        "         bool_or(kind = 'handoff') AS vendedor, bool_or(kind = 'add_to_cart') AS carrito"
        "    FROM events WHERE ts >= %s AND ts < %s GROUP BY store_id, session_id"
        "), cant AS ("
        "  SELECT DISTINCT ON (store_id, session_id, skus->>0) store_id, session_id, skus->>0 AS sku,"
        "         coalesce(results_count, 1) AS qty"
        "    FROM events WHERE kind IN ('add_to_cart', 'cart_qty') AND ts >= %s AND ts < %s"
        "   ORDER BY store_id, session_id, skus->>0, id DESC"
        "), val AS ("
        "  SELECT c.store_id, c.session_id, sum(c.qty * coalesce(p.price, 0)) AS valor"
        "    FROM cant c JOIN stores s ON s.id = c.store_id"
        "    LEFT JOIN LATERAL ("
        "      SELECT ci.price FROM catalog_items ci JOIN stores st ON st.id = ci.store_id"
        "       WHERE st.tenant_id = s.tenant_id AND ci.sku = c.sku"
        "       ORDER BY st.id = s.id DESC, st.catalog_updated_at DESC NULLS LAST LIMIT 1"
        "    ) p ON true"
        "   GROUP BY c.store_id, c.session_id"
        "), ord AS ("
        "  SELECT o.store_id, o.session_id,"
        "         sum(o.total) FILTER (WHERE o.status = 'completed') AS comprado,"
        "         sum(o.total) FILTER (WHERE o.status NOT IN ('completed', 'cancelled')) AS pedido"
        "    FROM orders o JOIN ev ON ev.store_id = o.store_id AND ev.session_id = o.session_id"
        "   GROUP BY o.store_id, o.session_id"
        ")"
        "SELECT t.name AS tenant, ev.escaneo, ev.escribio, ev.vendedor, ev.carrito,"
        "       ord.comprado::float, ord.pedido::float, val.valor::float"
        "  FROM ev JOIN stores s ON s.id = ev.store_id JOIN tenants t ON t.id = s.tenant_id"
        "  LEFT JOIN ord ON ord.store_id = ev.store_id AND ord.session_id = ev.session_id"
        "  LEFT JOIN val ON val.store_id = ev.store_id AND val.session_id = ev.session_id",
        (lo, hi, lo, hi),
    )
    por_tenant: dict[str, list] = {}
    for f in filas:
        por_tenant.setdefault(f["tenant"], []).append(f)
    tenants = [{"tenant": t, **resumir(fs)} for t, fs in por_tenant.items()]
    tenants.sort(key=lambda r: (r["escanearon"], r["carrito"]), reverse=True)
    return {"from": from_d, "to": to_d, "total": resumir(filas), "tenants": tenants}


if __name__ == "__main__":
    # Self-check offline (sin DB): forma del token y que los validators rechacen basura.
    import pydantic

    toks = {_qr_token() for _ in range(200)}
    assert all(len(t) == 8 and set(t) <= set("abcdefghijklmnopqrstuvwxyz234567") for t in toks)
    assert len(toks) == 200, "qr_token repitió en 200 tiradas"

    for bad in ({"name": "x", "slug": "Con Espacios"}, {"name": "", "slug": "ok"}):
        try:
            TenantIn(**bad)
            raise SystemExit(f"TenantIn aceptó algo inválido: {bad}")
        except pydantic.ValidationError:
            pass

    # M6: PLANS sale de plans.py, no de un set duplicado a mano.
    assert PLANS == {"esencial", "pro", "escala", "quoting", "en_linea"}
    PlanIn(plan="pro")
    PlanIn(plan="quoting")

    # Créditos: el rango se enforcea en el schema, y monthly_credits=None (apagar
    # la mesada) es un valor VÁLIDO, no un error de validación.
    assert CreditsIn(credits=0, monthly_credits=None).monthly_credits is None
    assert CreditsIn(credits=50).monthly_credits is None, "el default debe ser sin mesada"
    for malo in ({"credits": -1}, {"credits": 5, "monthly_credits": 0}):
        try:
            CreditsIn(**malo)
            raise SystemExit(f"CreditsIn aceptó algo inválido: {malo}")
        except pydantic.ValidationError:
            pass

    # Q0b: la descripción es opcional y tiene tope — es texto libre que va al prompt.
    assert StoreIn(name="x").description is None
    try:
        StoreIn(name="x", description="z" * 2001)
        raise SystemExit("StoreIn aceptó una descripción sin tope")
    except pydantic.ValidationError:
        pass

    # M9: fechas de pago y status.
    assert STATUSES == {"activo", "suspendido"}
    p = PaymentIn(last_payment_at="2026-01-15", next_due_at=None)
    assert p.last_payment_at.isoformat() == "2026-01-15" and p.next_due_at is None
    StatusIn(status="suspendido")

    print("admin_routes offline OK")
