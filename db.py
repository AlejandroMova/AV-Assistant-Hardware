"""Conexión a Postgres + runner de migraciones. M0 de PLAN-DASHBOARD.md.

psycopg3 + SQL plano, sin ORM ni Alembic: 6 tablas no lo justifican. Migraciones =
archivos schema/NNN_*.sql aplicados en orden, registrados en una tabla _migrations.
ponytail: subir a Alembic solo si el schema empieza a cambiar cada semana.

El pool se abre en el lifespan de server.py, no al importar — tests.py importa
server.py (y por lo tanto esto) sin Postgres a la mano.
"""
import asyncio
import logging
import os
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

import plans
from agent import CANONICAL_FIELDS, Store, _fold, _pdf_url
import embeddings

log = logging.getLogger("altavision.db")

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://altavision:altavision@localhost:5433/altavision"
)
SCHEMA_DIR = Path(__file__).parent / "schema"
SEED_SUPERADMIN_EMAIL = os.getenv("SEED_SUPERADMIN_EMAIL", "alexmova13@gmail.com")

pool = AsyncConnectionPool(
    DATABASE_URL, min_size=1, max_size=10, open=False,
    kwargs={"row_factory": dict_row},
)


async def query(sql, params=None):
    async with pool.connection() as conn:
        cur = await conn.execute(sql, params)
        return await cur.fetchall()


async def query_one(sql, params=None):
    rows = await query(sql, params)
    return rows[0] if rows else None


async def execute(sql, params=None):
    async with pool.connection() as conn:
        cur = await conn.execute(sql, params)
        return cur.rowcount


async def set_user_stores(email, store_ids, tenant_id) -> list[dict]:
    """Reemplaza las tiendas de un usuario por `store_ids` (DELETE + INSERT en una
    transacción, como create_order) — llamarla de nuevo con otra lista reasigna en
    vez de acumular. Filtra contra `tenant_id` para que un store_id de otro tenant
    (typo, o un form viejo) se ignore en vez de colarse. Regresa las tiendas que
    sí quedaron asignadas (id, name, language) — de ahí sale el locale del invite.
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM user_stores WHERE user_email = %s", (email,))
            if not store_ids:
                return []
            cur = await conn.execute(
                "INSERT INTO user_stores (user_email, store_id)"
                " SELECT %s, s.id FROM stores s"
                " WHERE s.tenant_id = %s AND s.id = ANY(%s::uuid[])"
                " RETURNING store_id",
                (email, tenant_id, store_ids),
            )
            assigned = await cur.fetchall()
            if not assigned:
                return []
            rows = await conn.execute(
                "SELECT id, name, language FROM stores WHERE id = ANY(%s::uuid[])",
                ([r["store_id"] for r in assigned],),
            )
            return await rows.fetchall()


# --- Resolución de tienda para el chat (M2) ---
# Caché en proceso con TTL de 60s: sin invalidación explícita a propósito, así
# funciona igual con varias instancias de Railway (ver PLAN-DASHBOARD.md).
# Un cambio de catálogo o de branding tarda <=60s en verse en el chat.
STORE_TTL = 60
_store_cache: dict[str, tuple[float, tuple[Store | None, bool]]] = {}


async def load_store_by_token(qr_token):
    """(store, suspended) de la sucursal cuyo stores.qr_token == qr_token.
    store es None si el token no existe en absoluto. suspended es True cuando la
    tienda sí existe pero su tenant tiene status != 'activo' — distinción que pide
    M9: un token borrado da 404 ("tienda no encontrada"), un tenant suspendido da
    403 ("Servicio no disponible") en vez de confundirse con el mismo 404."""
    now = time.monotonic()
    hit = _store_cache.get(qr_token)
    if hit and now - hit[0] < STORE_TTL:
        return hit[1]

    row = await query_one(
        f"SELECT {_STORE_COLS} FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.qr_token = %s",
        (qr_token,),
    )
    store, suspended = None, False
    if row is not None:
        # Un tenant sin la feature `assistant` (p.ej. plan `quoting`) no compró
        # este producto — su qr_token existe (se genera al crear cualquier
        # tienda) pero /chat no debe servirlo igual que a un tenant suspendido.
        # Mismo 403 "Servicio no disponible": para el cliente que escaneó el QR
        # es la misma experiencia, y no crea un tercer estado que cada llamador
        # tendría que aprender a distinguir.
        # M14: el asistente en línea no depende del plan sino de su propio switch
        # (tenants.online_enabled) — es producto aparte.
        vendido = row["online_enabled"] if row["kind"] == "online" else plans.has(row["plan"], "assistant")
        if row["status"] != "activo" or not vendido:
            suspended = True
        else:
            store = await _build_store(row)
    result = (store, suspended)
    _store_cache[qr_token] = (now, result)
    return result


async def load_store_by_slug(slug):
    """M14: (store, suspended) del asistente en línea del tenant `slug` — lo que abre
    <slug>.altavision.ai sin token. Resuelve el token de su fila online y de ahí todo es
    load_store_by_token (mismo caché, mismo gating). (None, False) si el tenant no existe
    o nunca se le prendió el en línea."""
    row = await query_one(
        "SELECT s.qr_token FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE t.slug = %s AND s.kind = 'online'",
        (slug,),
    )
    return await load_store_by_token(row["qr_token"]) if row else (None, False)


# M14: conversaciones del mes del asistente en línea, para cortarlo al llegar a
# tenants.online_conv_limit. Mismo TTL que el caché de tiendas.
# ponytail: con varias instancias cada una cuenta por su lado y se pasa por a lo más
# 60 s de conversaciones nuevas; si eso importa, contar contra la DB en cada sesión nueva.
_conv_cache: dict[str, tuple[float, int]] = {}


async def online_conversations(store_id) -> int:
    now = time.monotonic()
    hit = _conv_cache.get(store_id)
    if hit and now - hit[0] < STORE_TTL:
        return hit[1]
    row = await query_one(
        "SELECT count(DISTINCT session_id) AS n FROM events WHERE store_id = %s"
        " AND kind = 'user_message' AND ts >= date_trunc('month', now())",
        (store_id,),
    )
    _conv_cache[store_id] = (now, row["n"])
    return row["n"]


# Columnas que el cerebro necesita de una tienda. Una sola constante porque las
# consumen dos caminos distintos: el chat entra por qr_token, quoting por store_id.
_STORE_COLS = (
    "s.id, s.name, s.location, s.language, s.store_map, s.description, t.status, t.plan,"
    # ponytail: la llave es la de NetPay porque es el único proveedor; con un 2º, checar la de s.payment_provider
    " s.special_request, s.welcome_subtitle, s.timezone,"
    # Prototipo Américas (031): sin precios no se cobra en el chat.
    " s.payment_link AND t.netpay_secret IS NOT NULL AND NOT t.sin_precios AS pay_link, t.sin_precios,"
    " t.brand_logo_url, t.brand_accent, t.brand_navbar_bg, t.brand_navbar_text, t.brand_slogan,"
    # M14: asistente en línea
    " s.kind, s.tenant_id, s.qr_token, t.online_enabled, t.online_conv_limit, s.catalog_mode, s.catalog_store_id,"
    " s.pickup_mode, s.pickup_store_id, s.pickup_days_min, s.pickup_days_max, s.shipping_enabled,"
    " s.shipping_cost, s.free_shipping_from, s.shipping_days_min, s.shipping_days_max,"
    " s.shipping_coverage, s.contact_phone, s.hours, s.privacy_url,"
    # Factura en el carrito (027_factura.sql): un interruptor para todo el tenant.
    " t.invoice_enabled,"
    # 029: carrito y pedidos por sucursal; el en línea siempre vende.
    " (s.orders_enabled OR s.kind = 'online') AS orders"
)


async def _catalog_ids(row) -> list:
    """De qué tienda(s) sale el catálogo. Una sucursal: la suya. El en línea (M14), según
    catalog_mode: su propio CSV, el de una sucursal, o el de todas las sucursales."""
    if row["kind"] != "online" or row["catalog_mode"] == "propio":
        return [row["id"]]
    if row["catalog_mode"] == "sucursal":
        return [row["catalog_store_id"] or row["id"]]  # sin sucursal elegida: el propio
    filas = await query(
        "SELECT id FROM stores WHERE tenant_id = %s AND kind = 'tienda' ORDER BY created_at",
        (row["tenant_id"],),
    )
    return [f["id"] for f in filas] or [row["id"]]


async def catalog_ids_of(store_id) -> list:
    """_catalog_ids de una tienda por id, sin armar el Store (cupones, campañas)."""
    row = await query_one(
        "SELECT id, kind, tenant_id, catalog_mode, catalog_store_id FROM stores WHERE id = %s", (store_id,)
    )
    return await _catalog_ids(row) if row else []


async def _online_config(row) -> dict:
    """La configuración del en línea tal como la usan el prompt, /public/config y
    /public/orders. Envío solo si está prendido Y hay con qué cobrar el link."""
    if row["kind"] != "online":
        return {}
    sql = "SELECT id::text, name, location, hours FROM stores WHERE tenant_id = %s AND kind = 'tienda'"
    params = [row["tenant_id"]]
    if row["pickup_mode"] == "fija" and row["pickup_store_id"]:
        sql += " AND id = %s"
        params.append(row["pickup_store_id"])
    sucursales = await query(sql + " ORDER BY created_at", params)
    return {
        "token": row["qr_token"],
        "pickup_mode": row["pickup_mode"],
        "pickup_stores": sucursales,
        "pickup_days": [row["pickup_days_min"], row["pickup_days_max"]],
        # Sin precios (prototipo Américas) no hay nada que cobrar: el vendedor lo acuerda.
        "shipping": row["shipping_enabled"] and (row["pay_link"] or row["sin_precios"]),
        "shipping_cost": float(row["shipping_cost"]),
        "free_shipping_from": float(row["free_shipping_from"]) if row["free_shipping_from"] else None,
        "shipping_days": [row["shipping_days_min"], row["shipping_days_max"]],
        "shipping_coverage": row["shipping_coverage"] or "",
        "contact_phone": row["contact_phone"] or "",
        "hours": row["hours"] or "",
        "privacy_url": row["privacy_url"] or "",
        "conv_limit": row["online_conv_limit"],
    }


async def _build_store(row) -> Store:
    """Fila de stores+tenants -> Store con su catálogo cargado."""
    catalog_ids = await _catalog_ids(row)
    # Con varias tiendas (en línea, modo "todas") un sku repetido sale de la sucursal cuyo
    # catálogo se subió más recientemente: es el precio y la existencia más al día (decisión
    # del usuario). ponytail: precio y stock de esa sucursal aunque otra lo tenga distinto; si
    # el pedido se recoge en otra, lo resuelve la tienda (pendiente en CLAUDE.md "En línea").
    items = await query(
        "SELECT DISTINCT ON (ci.sku) ci.sku, ci.name, ci.description, ci.category, ci.brand,"
        "       ci.price, ci.stock, ci.unit, ci.image, ci.manual_url"
        "  FROM catalog_items ci JOIN stores s ON s.id = ci.store_id"
        " WHERE ci.store_id = ANY(%s)"
        " ORDER BY ci.sku, s.catalog_updated_at DESC NULLS LAST, s.created_at DESC",
        (catalog_ids,),
    )
    catalog = [_clean_item(it) for it in items]

    # Fichas (M-facts): datos investigados en internet por sku+clave -- ver
    # product_facts. Un solo SELECT para toda la tienda, agrupado en memoria por
    # sku; agent.search_catalog las busca por valor y show_product_card las
    # regresa tal cual en el resultado, así el modelo no vuelve a investigar lo
    # que ya se guardó (para otro cliente, incluso en otra sesión).
    # Las del catálogo prestado y las que guardó esta misma tienda (el en línea guarda las suyas).
    fichas = await query(
        "SELECT sku, clave, valor FROM product_facts WHERE store_id = ANY(%s)",
        (list({*catalog_ids, row["id"]}),),
    )
    por_sku = {}
    for f in fichas:
        por_sku.setdefault(f["sku"], {})[f["clave"]] = f["valor"]
    for it in catalog:
        it["ficha"] = por_sku.get(it["sku"], {})

    # Fotos corregidas a mano (catalog_photos, 030): por tenant, ganan sobre el CSV y la
    # búsqueda perezosa; vacía = sin foto y no se vuelve a buscar (Store.fotos_fijas).
    fijas = {f["sku"]: f["image"] for f in await query(
        "SELECT sku, image FROM catalog_photos WHERE tenant_id = %s", (row["tenant_id"],))}
    for it in catalog:
        if it["sku"] in fijas:
            it["image"] = fijas[it["sku"]] or ""

    # Fichas técnicas en PDF (M13): solo los títulos -- van al prompt de la tienda para
    # que el modelo sepa qué hay; las páginas se leen bajo demanda (buscar_fichas).
    documentos = await query(
        "SELECT d.id::text AS id, d.marca, d.titulo, coalesce(d.productos, '{}') AS productos,"
        " coalesce(d.minusculas, '{}') AS minusculas, coalesce(d.palabras, '{}') AS palabras FROM store_documentos sd"
        " JOIN documentos d ON d.id = sd.documento_id WHERE sd.store_id = %s"
        " ORDER BY d.marca, d.titulo",
        (row["id"],),
    )

    return Store(
        id=str(row["id"]),
        name=row["name"],
        location=row["location"] or "",
        language=row["language"],
        store_map=row["store_map"] or "",
        description=row["description"] or "",
        catalog=catalog,
        catalog_by_sku={it["sku"]: it for it in catalog},
        fotos_fijas=frozenset(fijas),
        brand={
            "logo": row["brand_logo_url"],
            "accent": row["brand_accent"],
            "navbar_bg": row["brand_navbar_bg"],
            "navbar_text": row["brand_navbar_text"],
            "slogan": row["brand_slogan"],
        },
        photos=plans.has(row["plan"], "chat_photos"),
        special_request=row["special_request"] or "",
        welcome_subtitle=row["welcome_subtitle"] or "",
        pay_link=row["pay_link"],
        sin_precios=row["sin_precios"],
        invoice=row["invoice_enabled"],
        orders=row["orders"],
        timezone=row["timezone"],
        documentos=documentos,
        channel=row["kind"],
        online=await _online_config(row),
        catalog_ids=[str(i) for i in catalog_ids],
    )


async def load_store(store_id) -> Store | None:
    """Store por id, para cotizaciones. SIN caché a propósito: una cotización se
    corre a mano unas cuantas veces al día, no 100 veces por minuto como /chat —
    y así una descripción recién editada aplica de inmediato en vez de en 60s."""
    row = await query_one(
        f"SELECT {_STORE_COLS} FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.id = %s",
        (store_id,),
    )
    return await _build_store(row) if row is not None else None


def _con_imagenes_viejas(rows, imagenes_viejas):
    """Rellena `image` desde `imagenes_viejas` (dict sku -> url) cuando la fila
    nueva la trae vacía. Puro, sin DB, para probarlo sin Postgres. Lo usa
    replace_catalog para que una imagen encontrada por búsqueda perezosa
    (update_catalog_image) no se pierda cada vez que la tienda sube su CSV otra
    vez -- bug real: antes de esto, el DELETE + INSERT de replace_catalog
    borraba cualquier imagen que no viniera del CSV, aunque el CSV nunca la
    trajo en primer lugar."""
    return [{**r, "image": r.get("image") or imagenes_viejas.get(r["sku"])} for r in rows]


async def replace_catalog(store_id, rows, warnings):
    """M3 — reemplaza el catálogo de una tienda: DELETE + INSERT en una sola
    transacción (entra completo o no entra nada). Marca origen 'csv', sella
    catalog_updated_at y guarda los warnings del último parseo para
    /catalog/status. El caché de load_store_by_token (TTL 60s) recoge el cambio
    solo — sin invalidación explícita, igual que con multi-instancia.

    Antes del DELETE, lee qué imágenes tenía cada sku (ver _con_imagenes_viejas)
    y las conserva si la fila nueva llega sin imagen -- product_facts no
    necesita este cuidado porque su FK apunta a `stores`, no a `catalog_items`."""
    from psycopg.types.json import Jsonb

    async with pool.connection() as conn:
        async with conn.transaction():
            viejas = await conn.execute(
                "SELECT sku, image FROM catalog_items WHERE store_id = %s AND image IS NOT NULL",
                (store_id,),
            )
            imagenes_viejas = {r["sku"]: r["image"] for r in await viejas.fetchall()}
            rows = _con_imagenes_viejas(rows, imagenes_viejas)
            payload = [tuple([store_id, *(r[f] for f in CANONICAL_FIELDS)]) for r in rows]

            await conn.execute("DELETE FROM catalog_items WHERE store_id = %s", (store_id,))
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO catalog_items (store_id, sku, name, description,"
                    " category, brand, price, stock, unit, image, manual_url)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    payload,
                )
            await conn.execute(
                "UPDATE stores SET catalog_source = 'csv', catalog_updated_at = now(),"
                " catalog_warnings = %s WHERE id = %s",
                (Jsonb(warnings), store_id),
            )


async def update_catalog_image(store_ids, sku, url):
    """Búsqueda perezosa de imagen (agent.show_product_card, vía el callback
    persist_image que server.py cablea): la primera vez que un producto sin
    imagen se muestra, se busca por marca+nombre y se guarda aquí -- para que
    ninguna sesión futura de ESTA tienda tenga que pagar esa búsqueda de nuevo
    (cada tienda tiene su propia fila en catalog_items, aunque venda la misma
    marca que otra)."""
    await execute(
        "UPDATE catalog_items SET image = %s WHERE store_id = ANY(%s::uuid[]) AND sku = %s",
        (url, store_ids, sku),
    )


async def upsert_product_fact(store_id, sku, clave, valor, fuente):
    """Búsqueda perezosa de datos (agent.guardar_ficha, vía el callback
    persist_fact que server.py cablea): guarda o actualiza UN dato de UN
    producto. Mismo patrón que update_catalog_image, pero por (sku, clave) en
    vez de solo sku, y en su propia tabla (ver schema/009_product_facts.sql
    para el porqué de la FK a stores en vez de catalog_items)."""
    await execute(
        "INSERT INTO product_facts (store_id, sku, clave, valor, fuente)"
        " VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (store_id, sku, clave)"
        " DO UPDATE SET valor = excluded.valor, fuente = excluded.fuente,"
        " updated_at = now()",
        (store_id, sku, clave, valor, fuente),
    )


async def list_product_facts(store_id, q=None):
    """Para /admin (superadmin) — ve y corrige lo que el asistente investigó.
    `q` filtra por sku, clave o valor (ILIKE), para no scrollear un catálogo
    grande. Trae el nombre del producto vía JOIN, no solo el sku suelto."""
    if q:
        return await query(
            "SELECT f.sku, c.name AS nombre, f.clave, f.valor, f.fuente, f.updated_at"
            "  FROM product_facts f LEFT JOIN catalog_items c"
            "    ON c.store_id = f.store_id AND c.sku = f.sku"
            " WHERE f.store_id = %s"
            "   AND (f.sku ILIKE %s OR f.clave ILIKE %s OR f.valor ILIKE %s)"
            " ORDER BY f.updated_at DESC",
            (store_id, f"%{q}%", f"%{q}%", f"%{q}%"),
        )
    return await query(
        "SELECT f.sku, c.name AS nombre, f.clave, f.valor, f.fuente, f.updated_at"
        "  FROM product_facts f LEFT JOIN catalog_items c"
        "    ON c.store_id = f.store_id AND c.sku = f.sku"
        " WHERE f.store_id = %s"
        " ORDER BY f.updated_at DESC",
        (store_id,),
    )


async def delete_product_fact(store_id, sku, clave) -> int:
    """El superadmin borra un dato que resultó mal investigado -- la próxima vez
    que el asistente lo necesite, lo vuelve a buscar (misma búsqueda perezosa).
    Regresa cuántas filas borró (0 = no existía esa ficha), para que la ruta
    dé 404 en vez de un 200 silencioso."""
    return await execute(
        "DELETE FROM product_facts WHERE store_id = %s AND sku = %s AND clave = %s",
        (store_id, sku, clave),
    )


# --- Fichas técnicas en PDF (M13) ---

async def guardar_documento(marca, titulo, pdf, paginas, vectores=None, productos=None, minusculas=None,
                            palabras=None) -> dict:
    """Documento + sus páginas ya verificadas por el superadmin, en una transacción.
    `paginas[i]` es la página i+1 del PDF; una vacía (portada, página de puras imágenes) no se
    guarda, pero las demás conservan su número -- el link abre el PDF en esa página.
    `busqueda` pesa más el título (A) que el texto (B), y va sin acentos (_fold) de los
    dos lados: aquí y en buscar_fichas. `vectores`: uno por página NO vacía, en orden (None =
    sin vectores; `python embeddings.py` los calcula después). `productos`: los nombres de
    producto que escribe la ficha (documentos_routes.productos_de_ficha)."""
    llenas = [(n, t.strip()) for n, t in enumerate(paginas, start=1) if t.strip()]
    vectores = vectores or [None] * len(llenas)
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "INSERT INTO documentos (marca, titulo, pdf, productos, minusculas, palabras)"
                " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id::text AS id, marca, titulo, created_at",
                (marca, titulo, pdf, productos, minusculas, palabras),
            )
            doc = await cur.fetchone()
            async with conn.cursor() as c:
                await c.executemany(
                    "INSERT INTO documento_paginas (documento_id, pagina, texto, busqueda, embedding) VALUES"
                    " (%s, %s, %s, setweight(to_tsvector('spanish', %s), 'A')"
                    " || setweight(to_tsvector('spanish', %s), 'B'), %s)",
                    [(doc["id"], n, texto, _fold(titulo), _fold(texto), v and embeddings.a_bytes(v))
                     for (n, texto), v in zip(llenas, vectores)],
                )
    return {**doc, "pdf_url": _pdf_url(doc["id"]), "paginas": len(llenas),
            "vectores": any(v is not None for v in vectores)}


async def vectorizar_paginas_pendientes() -> int:
    """Calcula el vector de las páginas que no lo tienen (subidas sin VOYAGE_API_KEY, o antes de
    la búsqueda híbrida). Regresa cuántas actualizó; 0 si Voyage no está disponible."""
    rows = await query(
        "SELECT p.documento_id, p.pagina, d.titulo, p.texto FROM documento_paginas p"
        " JOIN documentos d ON d.id = p.documento_id WHERE p.embedding IS NULL"
    )
    vectores = await embeddings.vectorizar(
        [embeddings.texto_de_pagina(r["titulo"], r["texto"]) for r in rows], "document")
    if not vectores:
        return 0
    async with pool.connection() as conn:
        async with conn.cursor() as c:
            await c.executemany(
                "UPDATE documento_paginas SET embedding = %s WHERE documento_id = %s AND pagina = %s",
                [(embeddings.a_bytes(v), r["documento_id"], r["pagina"]) for r, v in zip(rows, vectores)],
            )
    _vectores_cache.clear()
    return len(rows)


async def documentos_sin_productos() -> list[dict]:
    """[{id, paginas: [texto, ...]}] de las fichas subidas antes de calcular sus productos y minúsculas."""
    rows = await query(
        "SELECT d.id::text AS id, array_agg(p.texto ORDER BY p.pagina) AS paginas FROM documentos d"
        " JOIN documento_paginas p ON p.documento_id = d.id"
        " WHERE d.productos IS NULL OR d.minusculas IS NULL OR d.palabras IS NULL GROUP BY d.id"
    )
    return [dict(r) for r in rows]


async def guardar_productos(documento_id, productos, minusculas, palabras):
    await execute("UPDATE documentos SET productos = %s, minusculas = %s, palabras = %s WHERE id = %s",
                  (productos, minusculas, palabras, documento_id))


async def listar_documentos() -> list[dict]:
    return await query(
        "SELECT d.id::text AS id, d.marca, d.titulo, d.created_at,"
        " (SELECT count(*) FROM documento_paginas p WHERE p.documento_id = d.id) AS paginas,"
        " (SELECT count(*) FROM store_documentos sd WHERE sd.documento_id = d.id) AS tiendas"
        " FROM documentos d ORDER BY d.marca, d.titulo"
    )


async def pdf_de_documento(documento_id) -> bytes | None:
    row = await query_one("SELECT pdf FROM documentos WHERE id = %s", (documento_id,))
    return bytes(row["pdf"]) if row else None


async def borrar_documento(documento_id) -> int:
    # Las páginas y las asignaciones se van por el ON DELETE CASCADE.
    return await execute("DELETE FROM documentos WHERE id = %s", (documento_id,))


async def documentos_de_tienda(store_id) -> list[str]:
    rows = await query("SELECT documento_id::text AS id FROM store_documentos WHERE store_id = %s", (store_id,))
    return [r["id"] for r in rows]


async def asignar_documentos(store_id, documento_ids) -> list[str]:
    """Reemplaza qué fichas aplican a una tienda (DELETE + INSERT, como set_user_stores).
    Un id que no existe se ignora en vez de tronar. Regresa los que quedaron."""
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM store_documentos WHERE store_id = %s", (store_id,))
            cur = await conn.execute(
                "INSERT INTO store_documentos (store_id, documento_id)"
                " SELECT %s, d.id FROM documentos d WHERE d.id = ANY(%s::uuid[])"
                " RETURNING documento_id::text AS id",
                (store_id, documento_ids),
            )
            return [r["id"] for r in await cur.fetchall()]


# Búsqueda híbrida: cada ranking aporta 1/(RRF_K + lugar) a cada página y se ordena por la suma
# (reciprocal rank fusion) -- una página que sale arriba en los dos gana; una que sale en uno solo
# todavía entra, más abajo. RRF_K = 60 es el valor estándar.
RRF_K = 60
CANDIDATOS = 20  # de cada ranking
# La guía que el modelo cree que aplica suma lo mismo que salir 1º en otro ranking: empuja sus
# páginas, pero no descarta las demás (con un filtro, Haiku escogía la guía equivocada y se perdía).
EMPUJON_GUIA = 1 / (RRF_K + 1)
VECTORES_TTL = 60  # igual que el caché de la tienda
_vectores_cache: dict[str, tuple[float, list]] = {}


def _mezclar(rankings, documento_id=None, limite=3):
    """rankings: listas de (documento_id, pagina), la mejor primero -> las `limite` mejores claves."""
    puntos = {}
    for ranking in rankings:
        for lugar, clave in enumerate(ranking, start=1):
            puntos[clave] = puntos.get(clave, 0) + 1 / (RRF_K + lugar)
    for clave in puntos:
        if documento_id and clave[0] == documento_id:
            puntos[clave] += EMPUJON_GUIA
    return sorted(puntos, key=lambda c: puntos[c], reverse=True)[:limite]


async def _vectores_de_tienda(store_id):
    """[(documento_id, pagina, vector)] de las fichas de la tienda, en memoria VECTORES_TTL s.
    ponytail: una copia por tienda (~4 KB por página); con miles de páginas por tienda, pasar a
    pgvector en documento_paginas."""
    hit = _vectores_cache.get(store_id)
    if hit and time.monotonic() - hit[0] < VECTORES_TTL:
        return hit[1]
    rows = await query(
        "SELECT p.documento_id::text AS documento_id, p.pagina, p.embedding FROM documento_paginas p"
        " JOIN store_documentos sd ON sd.documento_id = p.documento_id AND sd.store_id = %s"
        " WHERE p.embedding IS NOT NULL",
        (store_id,),
    )
    paginas = [(r["documento_id"], r["pagina"], embeddings.de_bytes(r["embedding"])) for r in rows]
    _vectores_cache[store_id] = (time.monotonic(), paginas)
    return paginas


async def _ranking_palabras(store_id, texto):
    consulta = "replace(plainto_tsquery('spanish', %(q)s)::text, '&', '|')::tsquery"
    rows = await query(
        "SELECT p.documento_id::text AS documento_id, p.pagina FROM documento_paginas p"
        " JOIN store_documentos sd ON sd.documento_id = p.documento_id AND sd.store_id = %(store)s"
        f" WHERE p.busqueda @@ {consulta}"
        f" ORDER BY ts_rank_cd(p.busqueda, {consulta}) DESC LIMIT %(n)s",
        {"q": _fold(texto), "store": store_id, "n": CANDIDATOS},
    )
    return [(r["documento_id"], r["pagina"]) for r in rows]


async def buscar_fichas(store_id, texto, documento_id=None, limite=3, modo="hibrida", frase=None,
                        productos=()) -> list[dict]:
    """Las páginas de las fichas de ESTA tienda que mejor le pegan a `texto`. Búsqueda híbrida:
    - palabras: full-text de Postgres en español (stemming: "humedades" encuentra "humedad"),
      términos en OR, ts_rank_cd -- pega en nombres exactos (SELLORETEX) y números.
    - significado: vectores de Voyage (embeddings.py) -- "manchas blancas" encuentra "salitre".
    Se busca con la consulta del modelo (`texto`) Y con la `frase` del cliente tal cual: si el
    modelo cambió una palabra (en el eval, "sellotex" -> "Selloflex"), la frase la conserva. Los
    `productos` que nombró el cliente (agent._productos_del_cliente) suman un ranking por palabra
    exacta. Todo se mezcla con _mezclar; `documento_id` (la guía que escogió el modelo) empuja sus
    páginas. Sin Voyage, solo palabras. `modo` ("palabras" | "vectores" | "hibrida") es para
    eval_fichas.py. Con 49 fichas: solo palabras 37%, híbrida + guía + frase ~88-90%."""
    textos = [texto] + ([frase] if frase and _fold(frase).strip() != _fold(texto).strip() else [])
    palabras = ([*textos, " ".join(productos)] if productos else textos) if modo in ("palabras", "hibrida") else []

    async def por_vectores():
        if modo not in ("vectores", "hibrida"):
            return []
        vs, paginas = await asyncio.gather(embeddings.vectorizar(textos, "query"), _vectores_de_tienda(store_id))
        return [[(d, n) for d, n, _ in sorted(paginas, key=lambda p: embeddings.similitud(v, p[2]), reverse=True)[:CANDIDATOS]]
                for v in vs or []]

    # Todo en paralelo: 2-3 búsquedas por palabras y la llamada a Voyage.
    *rankings, vectoriales = await asyncio.gather(*(_ranking_palabras(store_id, t) for t in palabras), por_vectores())
    rankings += vectoriales

    mejores = _mezclar(rankings, documento_id, limite)
    if not mejores:
        return []
    rows = await query(
        "SELECT d.id::text AS documento_id, d.marca, d.titulo, p.pagina, p.texto FROM documento_paginas p"
        " JOIN documentos d ON d.id = p.documento_id"
        " JOIN unnest(%s::uuid[], %s::int[]) AS x(doc, pag) ON x.doc = p.documento_id AND x.pag = p.pagina",
        ([d for d, _ in mejores], [n for _, n in mejores]),
    )
    por_clave = {(r["documento_id"], r["pagina"]): r for r in rows}
    return [{**por_clave[c], "pdf_url": _pdf_url(c[0])} for c in mejores if c in por_clave]


def _clean_item(it):
    # price/stock vienen como Decimal de Postgres (numeric); el catálogo del
    # notebook/CSV usa float. Igualarlo mantiene search_catalog y
    # show_product_card idénticos entre orígenes.
    it = dict(it)
    for field in ("price", "stock"):
        if it[field] is not None:
            it[field] = float(it[field])
    return it


# --- Créditos y cotizaciones (producto `quoting`) ---
# El asistente QR se cuenta y no se corta (plans.py). Quoting es al revés: se vende
# por créditos y en 0 SÍ corta. Es una reversión deliberada de esa política, acotada
# a este producto y confirmada con el usuario.


class NoCredits(Exception):
    """Saldo agotado. quoting_routes lo traduce a 402."""


async def refill_credits(tenant_id) -> None:
    """Mesada mensual, perezosa (sin cron): se llama al entrar a cualquier ruta de
    quoting. monthly_credits NULL = cuenta demo -> el WHERE no matchea y NUNCA
    recarga, que es justo el requisito. credits_refilled_on hace el UPDATE
    idempotente aunque entren dos peticiones a la vez: la segunda re-evalúa el
    WHERE después del lock de fila y ya no matchea.

    ponytail: la mesada SE SUMA al saldo manual. Si debe RESETEAR en vez de sumar,
    cambiar `credits + monthly_credits` por `GREATEST(credits, monthly_credits)`.
    """
    await execute(
        "UPDATE tenants SET credits = credits + monthly_credits,"
        "       credits_refilled_on = date_trunc('month', current_date)::date"
        " WHERE id = %s AND monthly_credits IS NOT NULL"
        "   AND (credits_refilled_on IS NULL"
        "        OR credits_refilled_on < date_trunc('month', current_date))",
        (tenant_id,),
    )


async def create_quote(tenant_id, **campos) -> dict:
    """Cobra 1 crédito, saca folio e inserta la cotización — TODO en una
    transacción. Sin saldo -> NoCredits y no queda ni fila huérfana ni folio
    quemado.

    El `credits > 0` va DENTRO del UPDATE, no en un SELECT previo: entre leer el
    saldo y descontarlo hay una ventana, y en una ruta de dinero esa ventana es un
    bug, no un detalle. El mismo UPDATE incrementa quote_seq, así que el lock de la
    fila de tenants serializa también los folios: dos peticiones simultáneas del
    mismo tenant no pueden sacar el mismo número.

    quote_seq no se reinicia por año a propósito — el UNIQUE (tenant_id, number)
    aguanta el cambio de año solo, y un contador que se reinicia necesita saber en
    qué año iba, que es estado que nadie pidió.
    """
    from datetime import date

    from psycopg.types.json import Jsonb

    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "UPDATE tenants SET credits = credits - 1, quote_seq = quote_seq + 1"
                " WHERE id = %s AND credits > 0 RETURNING credits, quote_seq",
                (tenant_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise NoCredits
            number = f"Q-{date.today().year}-{row['quote_seq']:04d}"
            cur = await conn.execute(
                "INSERT INTO quotes (tenant_id, store_id, number, created_by, intake,"
                " lines, messages, summary, tax_rate, terms, valid_until, total,"
                " credit_charged_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())"
                " RETURNING *",
                (
                    tenant_id, campos["store_id"], number, campos["created_by"],
                    Jsonb(campos["intake"]), Jsonb(campos["lines"]), Jsonb(campos["messages"]),
                    campos["summary"], campos["tax_rate"], campos["terms"],
                    campos["valid_until"], campos["total"],
                ),
            )
            return await cur.fetchone()


async def charge_quote(tenant_id, quote_id) -> int:
    """Cobra 1 crédito por ESTA cotización, una sola vez en su vida. Devuelve el
    saldo restante. Ya cobrada -> devuelve el saldo sin recobrar (regenerar y
    corregir son gratis). Sin saldo -> NoCredits.

    Hoy create_quote ya cobró al crear el draft, así que en la práctica esto sale
    por el camino "ya cobrada". Es la red: si el punto de cobro se mueve a la
    generación del documento, esta función ya es correcta sin tocarla.

    El FOR UPDATE sobre la fila de `quotes` serializa dos peticiones del MISMO
    quote (doble clic en "Generate documents").
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT credit_charged_at FROM quotes WHERE id = %s AND tenant_id = %s"
                " FOR UPDATE",
                (quote_id, tenant_id),
            )
            q = await cur.fetchone()
            if q is None:
                raise LookupError("quote not found")
            if q["credit_charged_at"] is not None:
                cur = await conn.execute("SELECT credits FROM tenants WHERE id = %s", (tenant_id,))
                return (await cur.fetchone())["credits"]
            cur = await conn.execute(
                "UPDATE tenants SET credits = credits - 1"
                " WHERE id = %s AND credits > 0 RETURNING credits",
                (tenant_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise NoCredits
            await conn.execute(
                "UPDATE quotes SET credit_charged_at = now() WHERE id = %s", (quote_id,)
            )
            return row["credits"]


# Columnas de la orden del asistente en línea (M14) que llegan en `extra`
# (orders_routes.en_linea). Lista cerrada: el nombre de columna va al SQL tal cual.
ORDER_EXTRA = ("fulfillment", "pickup_store_id", "customer", "shipping", "shipping_cost",
               "needs_invoice", "eta_from", "eta_to", "cfdi_use", "invoice_consent_at")


async def create_order(store_id, session_id, lines, total, coupon=None, discount=0.0,
                       order_id=None, payment="mostrador", netpay_session_id=None, extra=None,
                       files=()) -> dict:
    """Saca folio (order_seq) e inserta la orden, TODO en una transacción — mismo
    patrón que create_quote, sin la parte de créditos: una orden no cobra nada.

    El UPDATE de order_seq y el INSERT van en la misma transacción con el lock de
    la fila de stores, así que dos clientes ordenando a la vez en la misma tienda
    no pueden sacar el mismo #N.

    `coupon` (fila de coupons, ya validada por coupons_routes.descuento): su uso se
    cuenta en la misma transacción, con el máximo DENTRO del UPDATE — dos clientes
    con el último uso no pasan los dos. Si ya no queda, LookupError y no hay orden.

    `payment='link'`: el link de NetPay ya se creó con `order_id` como referencia
    (orders_routes.create_order), por eso el id viene de fuera.

    `extra`: lo del asistente en línea y la factura (ORDER_EXTRA).

    `files`: la constancia de situación fiscal ({name, content_type, content}, de
    orders_routes.factura), en la misma transacción: o queda la orden con sus archivos o nada."""
    from psycopg.types.json import Jsonb

    async with pool.connection() as conn:
        async with conn.transaction():
            if coupon is not None:
                cur = await conn.execute(
                    "UPDATE coupons SET uses = uses + 1 WHERE id = %s AND active"
                    " AND (max_uses IS NULL OR uses < max_uses) RETURNING id",
                    (coupon["id"],),
                )
                if await cur.fetchone() is None:
                    raise LookupError("Este cupón ya no está disponible")
            cur = await conn.execute(
                "UPDATE stores SET order_seq = order_seq + 1 WHERE id = %s"
                " RETURNING order_seq",
                (store_id,),
            )
            row = await cur.fetchone()
            if row is None:
                raise LookupError("store not found")
            extra = {k: v for k, v in (extra or {}).items() if k in ORDER_EXTRA}
            for k in ("customer", "shipping"):
                if extra.get(k) is not None:
                    extra[k] = Jsonb(extra[k])
            cols = "".join(f", {k}" for k in extra)
            marcas = ", %s" * len(extra)
            cur = await conn.execute(
                "INSERT INTO orders (id, store_id, number, session_id, lines, total, coupon_code, discount,"
                f"                    payment, netpay_session_id{cols})"
                f" VALUES (coalesce(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s, %s, %s, %s{marcas})"
                " RETURNING id, number, total, discount, created_at",
                (order_id, store_id, row["order_seq"], session_id, Jsonb(lines), total,
                 coupon["code"] if coupon else None, discount, payment, netpay_session_id,
                 *extra.values()),
            )
            orden = await cur.fetchone()
            for f in files:
                await conn.execute(
                    "INSERT INTO order_invoice_files (order_id, name, content_type, content)"
                    " VALUES (%s, %s, %s, %s)",
                    (orden["id"], f["name"], f["content_type"], f["content"]),
                )
            return orden


async def last_order_for_session(store_id, session_id) -> dict | None:
    """La orden más reciente de esta sesión de chat -> {number, total, payment, paid}, o None.
    La usa `responder(orden)` del asistente (vía server._order_finder) para decir el #N real
    y si ya está pagada."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT number, total, payment, status, fulfillment, paid_at IS NOT NULL AS paid FROM orders WHERE store_id = %s AND session_id = %s"
            " ORDER BY created_at DESC LIMIT 1",
            (store_id, session_id),
        )
        return await cur.fetchone()


async def insert_costos(store_id, session_id, filas):
    """Las filas que costos.TURNO juntó en un turno del chat (server.procesar_turno)."""
    from psycopg.types.json import Jsonb

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO api_costos (store_id, session_id, proveedor, usd, detalle)"
                " VALUES (%s, %s, %s, %s, %s)",
                [(store_id, session_id, f["proveedor"], f["usd"], Jsonb(f["detalle"])) for f in filas],
            )


async def insert_event(store_id, session_id, kind, query=None, results_count=None, skus=None):
    """Único writer de `events` — server.py._event_logger y el endpoint de
    /public/cart (orders_routes.py) pasan por aquí en vez de repetir el INSERT."""
    from psycopg.types.json import Jsonb

    await execute(
        "INSERT INTO events (store_id, session_id, kind, query, results_count, skus)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (store_id, session_id, kind, query, results_count,
         Jsonb(skus) if skus is not None else None),
    )


def migrate():
    """Idempotente. Crea _migrations, aplica los .sql nuevos en orden (cada uno en
    su transacción), y siembra el superadmin si `users` está vacía. Se llama una
    sola vez en el startup, antes de servir — por eso es sync y abre su propia
    conexión en vez de usar el pool async.
    """
    with psycopg.connect(DATABASE_URL, autocommit=False) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _migrations ("
            " filename text PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        applied = {r[0] for r in conn.execute("SELECT filename FROM _migrations")}

        for path in sorted(SCHEMA_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            log.info("aplicando migración %s", path.name)
            conn.execute(path.read_text(encoding="utf-8"))  # sin params -> multi-statement OK
            conn.execute("INSERT INTO _migrations (filename) VALUES (%s)", (path.name,))
            conn.commit()

        _seed_superadmin(conn)
        conn.commit()


def _seed_superadmin(conn):
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return
    log.info("users vacía — sembrando superadmin %s", SEED_SUPERADMIN_EMAIL)
    conn.execute(
        "INSERT INTO users (email, role, tenant_id) VALUES (%s, 'superadmin', NULL)",
        (SEED_SUPERADMIN_EMAIL,),
    )


if __name__ == "__main__":
    # Self-check: corre la migración contra el DATABASE_URL actual, verifica que las
    # tablas + el superadmin quedaron, y prueba la ruta de dinero bajo concurrencia.
    # Necesita Postgres arriba (docker compose up -d db).
    import asyncio
    import re

    logging.basicConfig(level=logging.INFO)
    migrate()
    with psycopg.connect(DATABASE_URL) as c:
        tablas = {r[0] for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )}
        faltan = {"tenants", "stores", "users", "catalog_items", "events",
                  "quotes", "quote_docs", "orders", "product_facts"} - tablas
        assert not faltan, f"faltan tablas: {faltan}"
        n = c.execute("SELECT count(*) FROM users WHERE role = 'superadmin'").fetchone()[0]
        assert n >= 1, "no se sembró el superadmin"

    def _draft(**extra):
        base = dict(store_id=None, created_by=None, intake={}, lines=[], messages=[],
                    summary=None, tax_rate=0, terms=None, valid_until=None, total=0)
        return {**base, **extra}

    async def _check_creditos():
        """Un solo crédito y dos cotizaciones a la vez: exactamente una cobra.
        Es LA prueba que justifica que el `credits > 0` viva dentro del UPDATE —
        con un SELECT previo, las dos pasarían y el saldo quedaría en -1."""
        if True:
            t = await query_one(
                "INSERT INTO tenants (name, slug, plan, credits) VALUES"
                " ('selfcheck', 'selfcheck-db-py', 'quoting', 1) RETURNING id"
            )
            tid = t["id"]
            try:
                r = await asyncio.gather(
                    create_quote(tid, **_draft()), create_quote(tid, **_draft()),
                    return_exceptions=True,
                )
                ok = [x for x in r if isinstance(x, dict)]
                sin = [x for x in r if isinstance(x, NoCredits)]
                assert len(ok) == 1 and len(sin) == 1, f"esperaba 1 y 1, salió {r}"
                saldo = (await query_one("SELECT credits FROM tenants WHERE id=%s", (tid,)))["credits"]
                assert saldo == 0, f"saldo quedó en {saldo}, no en 0"

                # Folio con el formato del contrato, y una sola cotización creada.
                assert re.fullmatch(r"Q-\d{4}-\d{4}", ok[0]["number"]), ok[0]["number"]
                n = await query_one("SELECT count(*) AS n FROM quotes WHERE tenant_id=%s", (tid,))
                assert n["n"] == 1

                # Regenerar es gratis: cobrar dos veces la MISMA cotización no mueve
                # el saldo, ni siquiera con el saldo ya en 0.
                for _ in range(2):
                    assert await charge_quote(tid, ok[0]["id"]) == 0
                saldo = (await query_one("SELECT credits FROM tenants WHERE id=%s", (tid,)))["credits"]
                assert saldo == 0, f"recobró una cotización ya sellada: {saldo}"

                # Cuenta demo: monthly_credits NULL no recarga nunca.
                await refill_credits(tid)
                saldo = (await query_one("SELECT credits FROM tenants WHERE id=%s", (tid,)))["credits"]
                assert saldo == 0, f"una cuenta demo se recargó sola: {saldo}"

                # Con mesada sí recarga, y solo una vez en el mes.
                await execute("UPDATE tenants SET monthly_credits = 10 WHERE id=%s", (tid,))
                await refill_credits(tid)
                await refill_credits(tid)
                saldo = (await query_one("SELECT credits FROM tenants WHERE id=%s", (tid,)))["credits"]
                assert saldo == 10, f"la mesada no es idempotente: {saldo}"
            finally:
                await execute("DELETE FROM tenants WHERE id = %s", (tid,))  # CASCADE

    async def _check_chat_bloqueado_para_quoting():
        """Un tenant de plan `quoting` no compró el asistente: su qr_token existe
        (se genera al crear cualquier tienda) pero load_store_by_token debe
        devolver suspended=True igual que un tenant realmente suspendido — es la
        línea que evita que ese tenant reciba el otro producto gratis."""
        if True:
            t = await query_one(
                "INSERT INTO tenants (name, slug, plan) VALUES"
                " ('selfcheck2', 'selfcheck-db-py-2', 'quoting') RETURNING id"
            )
            tid = t["id"]
            try:
                s = await query_one(
                    "INSERT INTO stores (tenant_id, name, language, qr_token)"
                    " VALUES (%s, 'x', 'English (US)', 'selfcheck2tok') RETURNING id",
                    (tid,),
                )
                store, suspended = await load_store_by_token("selfcheck2tok")
                assert store is None and suspended, (store, suspended)
            finally:
                await execute("DELETE FROM tenants WHERE id = %s", (tid,))  # CASCADE

    async def _check_orders():
        """Dos órdenes a la vez en la misma tienda no deben repetir folio —
        mismo argumento de concurrencia que create_quote, sin créditos de por
        medio."""
        if True:
            t = await query_one(
                "INSERT INTO tenants (name, slug, plan) VALUES"
                " ('selfcheck3', 'selfcheck-db-py-3', 'esencial') RETURNING id"
            )
            s = await query_one(
                "INSERT INTO stores (tenant_id, name, language, qr_token)"
                " VALUES (%s, 'x', 'Spanish (México)', 'selfcheck3tok') RETURNING id",
                (t["id"],),
            )
            try:
                r = await asyncio.gather(
                    create_order(s["id"], "sess-a", [], 0),
                    create_order(s["id"], "sess-b", [], 0),
                )
                assert {r[0]["number"], r[1]["number"]} == {1, 2}, r
            finally:
                await execute("DELETE FROM tenants WHERE id = %s", (t["id"],))  # CASCADE

    async def _run_checks():
        # Un solo pool para las pruebas: AsyncConnectionPool no se reabre una
        # vez cerrado, así que abrir/cerrar por función revienta la siguiente.
        await pool.open()
        try:
            await _check_creditos()
            await _check_chat_bloqueado_para_quoting()
            await _check_orders()
        finally:
            await pool.close()

    asyncio.run(_run_checks())
    print("migración + créditos OK —", sorted(tablas))
