"""Tienda: catálogo (subir CSV + estado) y perfil. M3 de PLAN-DASHBOARD.md +
Q0b del plan de quoting. Nivel: admin (y superadmin sobre cualquier tienda).

El CSV nunca se guarda: agent.parse_catalog() lo vuelve filas y se tira. Lo que
queda en `catalog_items` son los productos. Subir de nuevo = DELETE + INSERT en
una transacción (db.replace_catalog).

Ruteo: /api/stores/{id}/... — el id se valida contra el tenant del usuario
(_owned_store). Un admin solo toca sus tiendas; un superadmin, cualquiera.
`catalog_source` es solo una etiqueta ('csv' | 'api') — no guarda el archivo.

PUT /{sid}/profile (Q0b) edita description + store_map + el texto de bienvenida del chat. Vive en este módulo, y no
en admin_routes, por dos razones: admin_routes cuelga entero de require_superadmin
y esto lo edita el ADMIN, y el prefijo /api/stores con _owned_store ya resuelve
exactamente el chequeo de propiedad que hace falta.
ponytail: si crecen más campos de tienda, se parte a store_routes.py.
"""
import asyncio
import io
from zoneinfo import available_timezones

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import agent
import auth
import branding_routes
import db
import team_routes

router = APIRouter(prefix="/api/stores", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"

MAX_CSV_BYTES = 10 * 1024 * 1024  # ponytail: un catálogo de ferretería no llega a 10MB
SAMPLE_COLS = ("sku", "name", "category", "brand", "price", "stock", "unit")

MANUAL_URL_CHECK_CONCURRENCY = 10
MANUAL_URL_CHECK_TIMEOUT = 3.0
# Campos que puede rellenar agent.BRAND_URL_TEMPLATES -- mismo riesgo en los dos:
# un link roto, venga del CSV o de un template de marca.
URL_FIELDS = ("manual_url", "image")
FIELD_LABELS_URL = {"manual_url": "instructivo", "image": "imagen"}


async def _check_urls(client, urls):
    """HEAD (con fallback a GET si el sitio no soporta HEAD) a cada URL distinta.
    Timeout corto + concurrencia limitada para no colgar el endpoint con un
    catálogo grande. Devuelve el set de las que salieron rotas."""
    if not urls:
        return set()
    sem = asyncio.Semaphore(MANUAL_URL_CHECK_CONCURRENCY)

    async def _check(url):
        async with sem:
            try:
                resp = await client.head(url)
                if resp.status_code >= 400:
                    resp = await client.get(url)  # algunos sitios no responden HEAD
                return url, resp.status_code < 400
            except httpx.HTTPError:
                return url, False

    resultados = await asyncio.gather(*(_check(u) for u in urls))
    return {url for url, ok in resultados if not ok}


async def _check_and_clean_catalog_urls(rows):
    """Revisa manual_url e image de cada fila. Un link roto NO se queda guardado
    con un warning al lado -- se borra del row (None), para que el product card
    simplemente no muestre botón/imagen en vez de mostrar uno muerto. Solo avisa
    cuántos se limpiaron, para que el retailer sepa que un template de marca no
    está funcionando. No bloquea la subida."""
    warnings = []
    async with httpx.AsyncClient(timeout=MANUAL_URL_CHECK_TIMEOUT, follow_redirects=True) as client:
        for field in URL_FIELDS:
            urls = {r[field] for r in rows if r.get(field)}
            rotas = await _check_urls(client, urls)
            if not rotas:
                continue
            limpiadas = 0
            for r in rows:
                if r.get(field) in rotas:
                    r[field] = None
                    limpiadas += 1
            warnings.append(
                f"{limpiadas} producto(s) traían un link de {FIELD_LABELS_URL[field]} que no "
                f"cargó (ej. {next(iter(rotas))}) -- se dejó vacío en vez de guardarlo roto"
            )
    return warnings


async def _owned_store(store_id: str, user: dict) -> dict:
    row = await db.query_one(
        "SELECT s.*, t.name AS tenant_name FROM stores s"
        " JOIN tenants t ON t.id = s.tenant_id WHERE s.id = %s",
        (store_id,),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    if user["role"] != "superadmin" and str(row["tenant_id"]) != user["tenant_id"]:
        raise HTTPException(403, "esa tienda no es de tu tenant")
    return row


def _decode_csv(raw: bytes) -> str:
    # Excel / POS en México exportan con BOM o en cp1252 casi tan seguido como UTF-8.
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise HTTPException(400, "no se pudo leer el archivo como texto (¿es un CSV?)")


def _normalize(parsed):
    """Filas de parse_catalog -> listas para INSERT. Devuelve (rows, errors, warnings).
    errors != [] => 400 y no se toca la DB. warnings entran igual y se muestran."""
    errors, warnings = [], []

    rows = [r for r in parsed if any(v not in (None, "") for v in r.values())]
    if not rows:
        return [], ["el CSV no tiene filas de datos"], warnings
    if all(r["sku"] in (None, "") for r in rows):
        return [], ["no se encontró una columna de SKU / Código — nada que identificar"], warnings

    sin_sku = sum(r["sku"] in (None, "") for r in rows)
    if sin_sku:
        errors.append(f"{sin_sku} fila(s) sin SKU")

    # precio/stock que no castearon -> NULL + aviso: insertar el string crudo rompe
    # la columna numeric y aborta la transacción entera.
    for campo in ("price", "stock"):
        malos = sum(
            not isinstance(r[campo], (int, float)) and r[campo] not in (None, "")
            for r in rows
        )
        if malos:
            warnings.append(f"{malos} fila(s) con {campo} no numérico — quedaron vacías")
        for r in rows:
            if not isinstance(r[campo], (int, float)):
                r[campo] = None

    # PK (store_id, sku): dedup last-wins dentro del mismo CSV.
    por_sku = {r["sku"]: r for r in rows if r["sku"] not in (None, "")}
    dups = len(rows) - sin_sku - len(por_sku)
    if dups:
        warnings.append(f"{dups} SKU duplicado(s) en el CSV — se usó la última fila de cada uno")
    return list(por_sku.values()), errors, warnings


@router.get("")
async def list_stores(user: dict = Depends(auth.current_user)):
    """Las tiendas que el usuario puede administrar. Alimenta /admin/catalogo."""
    where, params = "", ()
    if user["role"] != "superadmin":
        if not user["tenant_id"]:
            return []
        where, params = " AND s.tenant_id = %s", (user["tenant_id"],)
    # description/store_map: los usan las pantallas de perfil de tienda (Q0b) —
    # /admin/marca, /quotes/settings y /quotes/catalog reusan este mismo endpoint.
    # assets: QR(s) y cartel(es) que sube el superadmin (assets_routes) y lee
    # /admin/impresos — json_agg trae la lista completa en el mismo roundtrip,
    # igual que item_count de abajo; '[]' si la tienda todavía no tiene ninguno.
    return await db.query(
        "SELECT s.id, s.name, s.kind, s.location, s.description, s.store_map, s.timezone, s.welcome_subtitle,"
        "       t.name AS tenant,"
        "       s.catalog_source, s.catalog_updated_at,"
        "       (SELECT count(*) FROM catalog_items c WHERE c.store_id = s.id) AS item_count,"
        "       COALESCE((SELECT json_agg(json_build_object("
        "         'id', a.id, 'kind', a.kind, 'label', a.label,"
        "         'url', a.url, 'created_at', a.created_at)"
        "         ORDER BY a.created_at DESC)"
        "        FROM store_assets a WHERE a.store_id = s.id), '[]') AS assets"
        "  FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        # M14: el en línea es una "tienda" más (catálogo propio, cupones, analítica), pero
        # solo mientras esté prendido. `kind` deja que cada pantalla lo etiquete o lo salte.
        " WHERE (s.kind = 'tienda' OR t.online_enabled)" + where +
        " ORDER BY t.name, s.kind = 'online', s.created_at",
        params,
    )


class StoreProfileIn(BaseModel):
    """Perfil de la tienda que entra al system prompt de los dos agentes.

    Los topes no son decoración: esto es texto libre escrito por el cliente que se
    concatena al prompt en cada request. Sin tope, un pegado accidental de 200 KB
    infla el costo de cada conversación de esa tienda hasta que alguien lo note.

    name es None por default (no todos los que llaman a este endpoint mandan un
    nombre nuevo) y se ignora con COALESCE en el UPDATE en vez de limpiar la
    tienda a NULL — a diferencia de description/store_map, "sin valor" nunca
    debe borrar el nombre."""
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)
    store_map: str | None = Field(None, max_length=5000)
    # Zona IANA (America/Chihuahua). None = no cambia, como name.
    timezone: str | None = None
    # Texto junto a Polito en la bienvenida del chat. Si no viene, no cambia (Cotizaciones
    # usa este mismo endpoint y no lo manda); "" lo borra y el chat usa su texto de siempre.
    welcome_subtitle: str | None = Field(None, max_length=200)


@router.put("/{store_id}/profile")
async def update_profile(
    store_id: str, body: StoreProfileIn, user: dict = Depends(auth.current_user)
):
    """Q0b — description (qué es el negocio), store_map (los pasillos) y el texto de
    bienvenida del chat (welcome_subtitle, antes solo del superadmin). Una sola
    ruta para admin y superadmin: _owned_store ya distingue (un admin solo sus
    tiendas, el superadmin cualquiera).

    El caché de load_store_by_token tiene TTL de 60s y no se invalida a propósito
    (igual que catálogo y branding), así que el cambio tarda hasta un minuto en
    verse en el chat — la UI lo dice en vez de que parezca que no guardó."""
    await _owned_store(store_id, user)
    if body.timezone is not None and body.timezone not in available_timezones():
        raise HTTPException(400, "zona horaria no válida")
    con_subtitulo = "welcome_subtitle" in body.model_fields_set
    row = await db.query_one(
        "UPDATE stores SET name = COALESCE(%s, name), description = %s, store_map = %s,"
        " timezone = COALESCE(%s, timezone),"
        " welcome_subtitle = CASE WHEN %s THEN %s ELSE welcome_subtitle END"
        " WHERE id = %s RETURNING id, name, description, store_map, timezone, welcome_subtitle",
        (body.name, body.description, body.store_map, body.timezone,
         con_subtitulo, (body.welcome_subtitle or "").strip() or None, store_id),
    )
    return row


@router.get("/{store_id}/catalog/status")
async def catalog_status(store_id: str, user: dict = Depends(auth.current_user)):
    store = await _owned_store(store_id, user)
    sample = await db.query(
        f"SELECT {', '.join(SAMPLE_COLS)} FROM catalog_items"
        " WHERE store_id = %s ORDER BY sku LIMIT 5",
        (store_id,),
    )
    count = await db.query_one(
        "SELECT count(*) AS n FROM catalog_items WHERE store_id = %s", (store_id,)
    )
    return {
        "items": count["n"],
        "updated_at": store["catalog_updated_at"],
        "source": store["catalog_source"],
        "warnings": store["catalog_warnings"],
        "sample": sample,
    }


@router.post("/{store_id}/catalog")
async def upload_catalog(
    store_id: str,
    request: Request,
    dry_run: bool = Query(False),
    user: dict = Depends(auth.current_user),
):
    """Body = el CSV crudo (text/csv). ponytail: sin multipart — un solo archivo y
    ningún otro campo, así python-multipart no entra como dependencia.
    dry_run=true: parsea y devuelve preview + warnings SIN tocar la DB (la pantalla
    lo usa para el preview antes de confirmar)."""
    await _owned_store(store_id, user)
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "el CSV pasa de 10 MB")

    parsed, parse_warnings = agent.parse_catalog(io.StringIO(_decode_csv(raw)))
    rows, errors, norm_warnings = _normalize(parsed)
    warnings = parse_warnings + norm_warnings

    if errors:
        # 400 con los warnings incluidos y sin tocar la DB (contrato de M3).
        raise HTTPException(400, {"errors": errors, "warnings": warnings})

    warnings += await _check_and_clean_catalog_urls(rows)

    sample = [{k: r[k] for k in SAMPLE_COLS} for r in rows[:5]]
    if dry_run:
        return {"dry_run": True, "item_count": len(rows), "warnings": warnings, "sample": sample}

    await db.replace_catalog(store_id, rows, warnings)
    return {"item_count": len(rows), "warnings": warnings, "sample": sample}


# --- Fotos de producto (Catálogo → «Fotos») ---
# La búsqueda perezosa (agent.search_product_image) puede guardar una foto equivocada; aquí el
# admin (y el superadmin) la quita o sube la suya. Por tenant + sku (catalog_photos, 030): vale
# para todas sus sucursales y el en línea, y sobrevive a subir el CSV. El chat la ve en <= 60 s
# (caché de load_store_by_token). Todos los planes con asistente, sin flag en plans.py.
photos_router = APIRouter(prefix="/api/catalog/photos", dependencies=[Depends(auth.require_admin)])

FOTOS_POR_PAGINA = 50
FOTO_EXT_BY_TYPE = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
MAX_FOTO_BYTES = 900 * 1024  # pasa por una Server Action (tope de 1 MB de Next), como la de campañas


async def _tenant_y_sku(user, tenant_id, sku):
    """El tenant del usuario (el superadmin lo manda en ?tenant_id=) y que el sku esté en el
    catálogo de alguna de sus tiendas: una corrección huérfana nunca se vería."""
    tid = await team_routes._tenant_id(user, tenant_id)
    existe = await db.query_one(
        "SELECT 1 FROM catalog_items ci JOIN stores s ON s.id = ci.store_id"
        " WHERE s.tenant_id = %s AND ci.sku = %s LIMIT 1", (tid, sku))
    if existe is None:
        raise HTTPException(404, "ese SKU no está en tu catálogo")
    return tid


@photos_router.get("")
async def list_photos(
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    q: str = Query("", max_length=100), todos: bool = Query(False), offset: int = Query(0, ge=0),
):
    """Productos del tenant (un renglón por sku) con la foto que ve el chat. Por default solo
    los que tienen foto: lo que se busca aquí es la equivocada. `todos` suma los sin foto."""
    tid = await team_routes._tenant_id(user, tenant_id)
    patron = f"%{q.strip()}%"
    rows = await db.query(
        "SELECT * FROM ("
        "  SELECT DISTINCT ON (ci.sku) ci.sku, ci.name, ci.brand,"
        "         CASE WHEN f.sku IS NULL THEN ci.image ELSE f.image END AS image,"
        "         f.sku IS NOT NULL AS corregida"
        "    FROM catalog_items ci JOIN stores s ON s.id = ci.store_id"
        "    LEFT JOIN catalog_photos f ON f.tenant_id = s.tenant_id AND f.sku = ci.sku"
        "   WHERE s.tenant_id = %s AND (ci.name ILIKE %s OR ci.sku ILIKE %s)"
        "   ORDER BY ci.sku, s.catalog_updated_at DESC NULLS LAST"
        ") x WHERE %s OR coalesce(image, '') <> ''"
        " ORDER BY name, sku LIMIT %s OFFSET %s",
        (tid, patron, patron, todos, FOTOS_POR_PAGINA + 1, offset),
    )
    return {"items": rows[:FOTOS_POR_PAGINA], "more": len(rows) > FOTOS_POR_PAGINA}


class QuitarFotoIn(BaseModel):
    sku: str = Field(min_length=1, max_length=200)


@photos_router.put("/remove")
async def remove_photo(
    body: QuitarFotoIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """«Quitar foto»: sin foto en todas las tiendas del tenant y no se vuelve a buscar."""
    tid = await _tenant_y_sku(user, tenant_id, body.sku)
    await db.execute(
        "INSERT INTO catalog_photos (tenant_id, sku, image) VALUES (%s, %s, NULL)"
        " ON CONFLICT (tenant_id, sku) DO UPDATE SET image = NULL, updated_at = now()",
        (tid, body.sku),
    )
    return {"sku": body.sku, "image": None}


@photos_router.post("/image")
async def upload_photo(
    request: Request, sku: str = Query(min_length=1, max_length=200),
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """«Subir foto»: body = la imagen cruda, como el logo y la de campañas. El sku va en el
    query y no en el path (un SKU puede traer "/")."""
    tid = await _tenant_y_sku(user, tenant_id, sku)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = FOTO_EXT_BY_TYPE.get(content_type)
    if ext is None:
        raise HTTPException(400, f"tipo de imagen no soportado: {content_type or '(vacío)'}")
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_FOTO_BYTES:
        raise HTTPException(413, "la imagen pasa de 900KB")
    # ponytail: Blob primero y luego un solo UPSERT. Si el UPSERT falla, queda un archivo
    # suelto en Blob que nadie enlaza; la DB nunca queda a medias. Con sufijo: URL nueva por
    # subida, el chat nunca ve una vieja en caché.
    url = await branding_routes.subir_blob(f"products/{tid}.{ext}", raw, content_type, sufijo=True)
    await db.execute(
        "INSERT INTO catalog_photos (tenant_id, sku, image) VALUES (%s, %s, %s)"
        " ON CONFLICT (tenant_id, sku) DO UPDATE SET image = EXCLUDED.image, updated_at = now()",
        (tid, sku, url),
    )
    return {"sku": sku, "image": url}


if __name__ == "__main__":
    # Self-check offline (sin DB): parseo + normalización de CSVs en español.
    def norm(csv_text):
        return _normalize(agent.parse_catalog(io.StringIO(csv_text))[0])

    # fila sin SKU -> error; el resto se normaliza igual
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\n"
        "PT-1,Pintura,Pintura,Comex,$28.50,34\n,Sin sku,x,y,1,1\n"
    )
    assert errors and "sin SKU" in errors[0], errors

    # dedup last-wins + casteo de precio con símbolo
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\n"
        "PT-1,Pintura,Pintura,Comex,$28.50,34\nPT-1,Pintura v2,Pintura,Comex,29,10\n"
    )
    assert not errors and len(rows) == 1 and rows[0]["price"] == 29.0, (errors, rows)
    assert any("duplicado" in w for w in warns), warns

    # precio no numérico -> NULL + warning, no rompe
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\nA-1,Cosa,C,M,N/A,5\n"
    )
    assert not errors and rows[0]["price"] is None, (errors, rows)
    assert any("no numérico" in w for w in warns), warns

    # headers desconocidos -> error, cero filas, la DB no se toca
    rows, errors, warns = norm("foo,bar,baz\n1,2,3\n")
    assert errors and not rows, (errors, rows)

    # _check_and_clean_catalog_urls: el camino sin urls no debe pegarle a la red.
    assert asyncio.run(_check_and_clean_catalog_urls([])) == []
    sin_urls = [{"manual_url": None, "image": ""}]
    assert asyncio.run(_check_and_clean_catalog_urls(sin_urls)) == []

    # Q0b: los topes del perfil. Son frontera de confianza — este texto se
    # concatena al system prompt de cada request de esa tienda.
    import pydantic

    assert StoreProfileIn().description is None, "todo opcional: guardar solo el mapa es válido"
    assert StoreProfileIn().name is None, "name ausente no debe intentar borrar el nombre"
    assert StoreProfileIn(description="  x  ").description == "  x  ", "no debe recortar aquí"
    for malo in ({"description": "z" * 2001}, {"store_map": "z" * 5001}, {"name": ""}):
        try:
            StoreProfileIn(**malo)
            raise SystemExit(f"StoreProfileIn aceptó algo sin tope: {list(malo)}")
        except pydantic.ValidationError:
            pass

    print("catalog_routes offline OK")
