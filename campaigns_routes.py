"""Campañas del asistente en línea (M15 de PLAN-DASHBOARD.md). Nivel: admin del tenant (y
superadmin con ?tenant_id=), solo si el superadmin le prendió el en línea.

Una campaña es un link `<slug>.altavision.ai/<campaña>`: abre el chat del en línea con su
propio color, imagen, título y subtítulo, le pone su cupón al carrito, manda solo `message`
como si lo escribiera el cliente y le dice la oferta al agente (agent.build_campaign).

- `router` (prefix `/api/campaigns`): crear (con su cupón, en la misma sentencia), listar con
  resultados, editar, borrar, subir la imagen y los productos para el buscador de SKUs.
- `cargar(store, slug)`: la campaña vigente para /public/config y /chat (caché 60 s).

El cupón de la campaña es un cupón normal de la fila online (sale en /admin/cupones); su
código es el slug en mayúsculas. Sus términos no se editan, como cualquier cupón; activar,
desactivar o cambiar el vencimiento de la campaña lo hace también en su cupón.
"""
import re
import time
from datetime import date

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

import auth
import branding_routes
import coupons_routes
import db
import online_routes

router = APIRouter(prefix="/api/campaigns", dependencies=[Depends(auth.require_admin)])

# Rutas del dashboard: en <slug>.altavision.ai/<x> ganan a una campaña (middleware.ts).
RESERVADOS = {"admin", "superadmin", "ordenes", "quotes", "login", "api", "chat", "privacidad"}
TOKEN_RE = re.compile(r"^[a-z2-7]{8}$")  # el /<token> de un QR de sucursal (next.config)
MAX_IMAGE_BYTES = 900 * 1024  # la imagen pasa por una Server Action (tope de 1 MB de Next)

_COLS = ("c.id, c.slug, c.name, c.message, c.offer, c.title, c.subtitle, c.image_url, c.accent,"
         " c.expires_at, c.active, c.created_at, c.coupon_id")


class CampaignText(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    offer: str = Field(min_length=1, max_length=2000)  # entra al prompt
    title: str | None = Field(None, max_length=120)
    subtitle: str | None = Field(None, max_length=300)
    # Viaja a una CSS custom property en chat.html: solo #rrggbb (mismo motivo que branding).
    accent: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    expires_at: date | None = None
    active: bool = True


class CampaignIn(CampaignText):
    slug: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    coupon: coupons_routes.CouponTerms | None = None  # None = campaña sin descuento

    @field_validator("slug")
    @classmethod
    def _no_choca(cls, v):
        if TOKEN_RE.match(v):
            raise ValueError("ese nombre se confunde con el código de un QR: agrégale un guion o una letra")
        if v in RESERVADOS:
            raise ValueError("ese nombre está reservado, usa otro")
        return v


def _limpio(body: CampaignText) -> dict:
    v = body.model_dump()
    for k in ("title", "subtitle"):
        v[k] = (v[k] or "").strip() or None
    return v


def _cupon(c: dict) -> dict | None:
    if not c["coupon_id"]:
        return None
    return {"id": c["coupon_id"], "code": c["coupon_code"], "kind": c["coupon_kind"],
            "value": float(c["coupon_value"]), "min_total": c["coupon_min_total"],
            "max_uses": c["coupon_max_uses"], "uses": c["coupon_uses"], "skus": c["coupon_skus"]}


@router.get("")
async def list_campaigns(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    online = await online_routes._online(user, tenant_id)
    # Sesiones de la campaña = las que server.chat_endpoint marcó con un evento `campaign` al
    # abrir el link. Pedidos y ventas: las órdenes de esas sesiones, sin los links sin pagar
    # (mismo filtro que la tabla de pedidos en línea).
    filas = await db.query(
        f"SELECT {_COLS}, cp.code AS coupon_code, cp.kind AS coupon_kind, cp.value AS coupon_value,"
        "        cp.min_total AS coupon_min_total, cp.max_uses AS coupon_max_uses, cp.uses AS coupon_uses,"
        "        cp.skus AS coupon_skus, coalesce(r.conversaciones, 0) AS conversaciones,"
        "        coalesce(r.pedidos, 0) AS pedidos, coalesce(r.ventas, 0) AS ventas"
        "  FROM campaigns c LEFT JOIN coupons cp ON cp.id = c.coupon_id"
        "  LEFT JOIN LATERAL ("
        "    SELECT count(DISTINCT e.session_id) AS conversaciones,"
        "           count(o.id) AS pedidos, coalesce(sum(o.total), 0) AS ventas"
        "      FROM events e LEFT JOIN orders o ON o.store_id = e.store_id AND o.session_id = e.session_id"
        "           AND NOT (o.payment = 'link' AND o.paid_at IS NULL)"
        "     WHERE e.store_id = c.store_id AND e.kind = 'campaign' AND e.query = c.id::text"
        "  ) r ON true"
        " WHERE c.store_id = %s ORDER BY c.created_at DESC",
        (online["id"],),
    )
    return {
        "slug": online["slug"],
        "campaigns": [{**{k: f[k] for k in f if not k.startswith("coupon_")},
                       "ventas": float(f["ventas"]), "coupon": _cupon(f)} for f in filas],
    }


@router.get("/products")
async def list_products(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    """El catálogo que ve el chat del en línea, para el buscador de SKUs del cupón."""
    online = await online_routes._online(user, tenant_id)
    return [{**p, "store_id": online["id"]} for p in await coupons_routes.catalog_products(online["id"])]


@router.post("", status_code=201)
async def create_campaign(
    body: CampaignIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    online = await online_routes._online(user, tenant_id)
    v = _limpio(body)
    campos = ("store_id", "slug", "name", "message", "offer", "title", "subtitle", "accent", "expires_at", "active")
    valores = (online["id"], *(v[k] for k in campos[1:]))
    try:
        if body.coupon is None:
            return await db.query_one(
                f"INSERT INTO campaigns ({', '.join(campos)}) VALUES ({', '.join(['%s'] * len(campos))})"
                " RETURNING id",
                valores,
            )
        t = body.coupon
        skus = await coupons_routes.validar_skus(online["id"], t.skus)
        # Una sola sentencia: o se crean los dos o ninguno.
        return await db.query_one(
            "WITH cp AS ("
            "  INSERT INTO coupons (store_id, code, description, kind, value, min_total, expires_at,"
            "                       max_uses, skus, active)"
            "  VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id)"
            f" INSERT INTO campaigns ({', '.join(campos)}, coupon_id)"
            f" SELECT {', '.join(['%s'] * len(campos))}, cp.id FROM cp RETURNING id",
            (online["id"], body.slug.upper(), f"Campaña {v['name']}", t.kind, t.value, t.min_total,
             v["expires_at"], t.max_uses, skus, v["active"], *valores),
        )
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, f"ya existe una campaña «{body.slug}» o un cupón {body.slug.upper()}")


@router.put("/{campaign_id}")
async def update_campaign(
    campaign_id: str, body: CampaignText,
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    online = await online_routes._online(user, tenant_id)
    v = _limpio(body)
    campos = ("name", "message", "offer", "title", "subtitle", "accent", "expires_at", "active")
    row = await db.query_one(
        f"WITH c AS (UPDATE campaigns SET {', '.join(f'{k} = %s' for k in campos)}"
        "            WHERE id = %s AND store_id = %s RETURNING id, coupon_id),"
        "     cp AS (UPDATE coupons SET active = %s, expires_at = %s FROM c WHERE coupons.id = c.coupon_id)"
        " SELECT id FROM c",
        (*(v[k] for k in campos), campaign_id, online["id"], v["active"], v["expires_at"]),
    )
    if row is None:
        raise HTTPException(404, "campaña no encontrada")
    return row


@router.delete("/{campaign_id}", status_code=204)
async def delete_campaign(
    campaign_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    # Las órdenes ya hechas guardan su coupon_code y discount: borrar el cupón no las mueve.
    online = await online_routes._online(user, tenant_id)
    row = await db.query_one(
        "WITH c AS (DELETE FROM campaigns WHERE id = %s AND store_id = %s RETURNING coupon_id),"
        "     cp AS (DELETE FROM coupons WHERE id IN (SELECT coupon_id FROM c))"
        " SELECT count(*) AS n FROM c",
        (campaign_id, online["id"]),
    )
    if not row["n"]:
        raise HTTPException(404, "campaña no encontrada")


@router.post("/{campaign_id}/image")
async def upload_image(
    campaign_id: str, request: Request,
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """Body = la imagen cruda, como el logo (branding_routes.upload_logo)."""
    online = await online_routes._online(user, tenant_id)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = branding_routes.LOGO_EXT_BY_TYPE.get(content_type)
    if ext is None:
        raise HTTPException(400, f"tipo de imagen no soportado: {content_type or '(vacío)'}")
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "la imagen pasa de 900KB")
    existe = await db.query_one(
        "SELECT 1 FROM campaigns WHERE id = %s AND store_id = %s", (campaign_id, online["id"])
    )
    if existe is None:
        raise HTTPException(404, "campaña no encontrada")
    # Con sufijo: cada imagen nueva tiene su URL y el chat nunca ve una vieja en caché.
    url = await branding_routes.subir_blob(f"campaigns/{campaign_id}.{ext}", raw, content_type, sufijo=True)
    return await db.query_one(
        "UPDATE campaigns SET image_url = %s WHERE id = %s RETURNING image_url", (url, campaign_id)
    )


# --- Para el chat: la campaña vigente de un link ---
# Mismo TTL y misma razón que db._store_cache: un cambio tarda <= 60 s en verse.
_cache: dict[tuple[str, str], tuple[float, dict | None]] = {}


async def cargar(store, slug: str | None) -> dict | None:
    """La campaña `slug` del en línea `store` si está activa y no venció (en la hora de la
    tienda); None si no (el chat sigue normal, sin error). Su cupón solo viene si todavía se
    puede usar (activo, sin vencer, con usos)."""
    if not slug or store.channel != "online":
        return None
    slug = slug.lower()
    now = time.monotonic()
    hit = _cache.get((store.id, slug))
    if hit and now - hit[0] < db.STORE_TTL:
        camp = hit[1]
    else:
        camp = await db.query_one(
            f"SELECT {_COLS} FROM campaigns c WHERE c.store_id = %s AND c.slug = %s", (store.id, slug)
        )
        if camp is not None:
            cupon = camp["coupon_id"] and await db.query_one(
                f"SELECT {coupons_routes._COLS} FROM coupons WHERE id = %s", (camp["coupon_id"],)
            )
            camp = {**camp, "id": str(camp["id"]), "cupon": cupon or None}
        _cache[(store.id, slug)] = (now, camp)
    dia = coupons_routes.hoy(store.timezone)
    if camp is None or not camp["active"] or (camp["expires_at"] and camp["expires_at"] < dia):
        return None
    try:
        coupons_routes.descuento(camp["cupon"], None, dia)
        # Sin precios (prototipo Américas) no hay cupones: enseñan montos.
        cupon = None if store.sin_precios else coupons_routes.publico(camp["cupon"])
    except ValueError:
        cupon = None
    return {
        "id": camp["id"], "slug": camp["slug"], "name": camp["name"], "message": camp["message"],
        "offer": camp["offer"], "title": camp["title"] or "", "subtitle": camp["subtitle"] or "",
        "image": camp["image_url"] or "", "accent": camp["accent"] or "",
        "expires_at": camp["expires_at"].isoformat() if camp["expires_at"] else None,
        "coupon": cupon,
    }


if __name__ == "__main__":
    # Self-check offline (sin DB) de las reglas del link.
    import pydantic

    base = dict(slug="oferta-taladros", name="Taladros", message="Quiero ver los taladros en oferta",
                offer="15% en taladros DeWalt")
    CampaignIn(**base)
    CampaignIn(**base, coupon={"kind": "percent", "value": 15, "skus": ["DW-1"]})
    for malo in ({"slug": "promoabc"},          # forma de token de QR
                 {"slug": "admin"},             # ruta del dashboard
                 {"slug": "Oferta"}, {"slug": "oferta--x"}, {"slug": "a/b"},
                 {"accent": "red"}, {"accent": "#fff;}"},
                 {"message": ""}, {"coupon": {"kind": "percent", "value": 150}}):
        try:
            CampaignIn(**{**base, **malo})
            raise SystemExit(f"CampaignIn aceptó {malo}")
        except pydantic.ValidationError:
            pass
    assert TOKEN_RE.match("promoabc") and TOKEN_RE.match("verano26") and not TOKEN_RE.match("verano28")  # 8 no es base32
    print("campaigns_routes offline OK")
