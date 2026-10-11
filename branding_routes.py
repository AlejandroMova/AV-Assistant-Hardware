"""Branding por tenant — logo y color. M5 de PLAN-DASHBOARD.md. Nivel: admin (por tenant).

Los 4 campos brand_* ya viven en `tenants` desde 001_init.sql (M0) — nada que migrar.
db.load_store_by_token (M2) ya los lee con JOIN a tenants y los cachea 60s; ese TTL es
lo que hace <60s el criterio de aceptación de este módulo, sin código extra aquí.

GET/PUT tocan los 3 colores y el slogan (los colores validados como #rrggbb — viajan directo a una CSS custom
property en chat.html, y un string libre ahí es inyección de CSS). El logo tiene su
propio POST porque es un archivo, no un string: así nunca se acepta una brand_logo_url
arbitraria sin pasar por la validación de tipo/tamaño.

Regla de frontera: el tenant sale de `users` del token (auth.current_user) para un
admin normal — nunca del request, no puede mandarlo a mano. Un superadmin no tiene
tenant propio, así que para él (y SOLO para él, M9 post-M10) el tenant sí viene del
request via `?tenant_id=` — así puede editar el branding de cualquier tenant desde
`/superadmin/[tid]/marca`, reusando este mismo endpoint en vez de uno aparte.

PUT/DELETE /netpay: la llave de NetPay del tenant (pagar con link en el chat de todas
sus sucursales). Por tenant y no por sucursal: una cadena cobra con una sola cuenta
NetPay, y NetPay guarda una sola URL de aviso por llave (ver 020_netpay_tenant.sql).
PUT /stores/{store_id}/payment: prender/apagar el pago con tarjeta y elegir proveedor de una
sucursal o del en línea (pagos.py; hoy solo NetPay). La llave sigue siendo del tenant.
PUT /stores/{store_id}/orders: prender/apagar carrito y pedidos de una sucursal (029); el
en línea siempre vende.
"""
import logging
import os
import re
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

import auth
import db
import netpay
import pagos

log = logging.getLogger("altavision.branding")

router = APIRouter(prefix="/api/branding", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LOGO_BYTES = 512 * 1024  # contrato del plan: "Validar content-type y tamaño (≤512KB)"
LOGO_EXT_BY_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}
BLOB_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()
BRAND_FIELDS = ("brand_logo_url", "brand_accent", "brand_navbar_bg", "brand_navbar_text", "brand_slogan")


async def subir_blob(path: str, raw: bytes, content_type: str, sufijo: bool) -> str:
    """Sube un archivo a Vercel Blob y regresa su URL pública. La usan el logo, los carteles
    (assets_routes) y la imagen de una campaña (campaigns_routes). `sufijo`: Vercel le agrega
    un pedazo al azar al nombre (una URL nueva por subida, sin caché vieja); sin él, la misma
    ruta se pisa."""
    if not BLOB_TOKEN:
        raise HTTPException(500, "BLOB_READ_WRITE_TOKEN no configurado en el backend")
    # Vercel Blob vía su API REST directa (PUT a blob.vercel-storage.com), sin el SDK
    # de JS — el backend es Python.
    # ponytail: esta llamada replica el contrato del SDK oficial de memoria, no está
    # verificada en vivo contra un BLOB_READ_WRITE_TOKEN real — probarla antes de confiar
    # en producción; si el shape de la respuesta cambió, ajustar el .json()["url"] de abajo.
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.put(
            f"https://blob.vercel-storage.com/{path}",
            content=raw,
            headers={
                "authorization": f"Bearer {BLOB_TOKEN}",
                "x-content-type": content_type,
                "x-add-random-suffix": "1" if sufijo else "0",
            },
        )
    if r.status_code >= 400:
        raise HTTPException(502, f"Vercel Blob rechazó la subida: {r.status_code} {r.text[:200]}")
    url = r.json().get("url")
    if not url:
        raise HTTPException(502, "Vercel Blob no devolvió una url")
    return url


def _resolve_tenant(user: dict, tenant_id: str | None) -> str:
    """Superadmin: el tenant SIEMPRE viene de ?tenant_id= (sin él, 400 — no hay
    tenant propio que asumir). Admin normal: siempre el suyo; si manda un
    tenant_id que no es el suyo, 403 — no se relaja la regla de frontera para él."""
    if user["role"] == "superadmin":
        if not tenant_id:
            raise HTTPException(400, "falta ?tenant_id= (requerido para superadmin)")
        return tenant_id
    if not user["tenant_id"]:
        raise HTTPException(403, "esta pantalla es de un admin con tenant, no de superadmin")
    if tenant_id and tenant_id != user["tenant_id"]:
        raise HTTPException(403, "no puedes editar la marca de otro tenant")
    return user["tenant_id"]


class BrandingIn(BaseModel):
    brand_accent: str | None = None
    brand_navbar_bg: str | None = None
    brand_navbar_text: str | None = None
    # Slogan de la tarjeta de bienvenida del chat (028_slogan.sql). Texto plano: chat.html lo
    # pinta con textContent. Vacío = NULL = sin línea.
    brand_slogan: str | None = Field(None, max_length=80)

    @field_validator("brand_accent", "brand_navbar_bg", "brand_navbar_text")
    @classmethod
    def _hex(cls, v):
        if v is not None and not HEX_RE.match(v):
            raise ValueError("color inválido — se espera #rrggbb")
        return v

    @field_validator("brand_slogan")
    @classmethod
    def _slogan(cls, v):
        return (v or "").strip() or None


@router.get("")
async def get_branding(
    tenant_id: str | None = Query(None),
    user: dict = Depends(auth.current_user),
):
    tid = _resolve_tenant(user, tenant_id)
    # netpay_key_hint: últimos 4 de la llave de NetPay (NULL = sin pago con tarjeta).
    row = await db.query_one(
        f"SELECT {', '.join(BRAND_FIELDS)}, netpay_key_hint, invoice_enabled FROM tenants WHERE id = %s", (tid,)
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    row["payment_providers"] = [{"id": k, "name": v} for k, v in pagos.NOMBRES.items()]
    # Tiendas del tenant, solo para que /admin/marca arme el iframe de preview
    # (/{qr_token}) sin un segundo endpoint — no es parte del branding en sí. El en línea
    # (M14) solo si está prendido: apagado, su preview sería un "no disponible". También
    # arman las filas de «Pagos con tarjeta» (payment_link/payment_provider por fila).
    row["stores"] = await db.query(
        "SELECT s.id, s.name, s.qr_token, s.kind, s.payment_link, s.payment_provider, s.orders_enabled FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.tenant_id = %s AND (s.kind = 'tienda' OR t.online_enabled) ORDER BY s.kind = 'online', s.created_at",
        (tid,),
    )
    return row


class StorePaymentIn(BaseModel):
    enabled: bool
    provider: str


@router.put("/stores/{store_id}/payment")
async def set_store_payment(
    store_id: uuid.UUID, body: StorePaymentIn, tenant_id: str | None = Query(None), user: dict = Depends(auth.current_user)
):
    """Pago con tarjeta de una sucursal o del en línea: prendido/apagado y con qué proveedor
    (pagos.PROVEEDORES). Llega al chat hasta 60 s después (caché de load_store_by_token)."""
    tid = _resolve_tenant(user, tenant_id)
    if body.provider not in pagos.PROVEEDORES:
        raise HTTPException(422, "proveedor de pago no soportado")
    row = await db.query_one(
        "UPDATE stores SET payment_link = %s, payment_provider = %s WHERE id = %s AND tenant_id = %s"
        " RETURNING payment_link, payment_provider",
        (body.enabled, body.provider, store_id, tid),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    return row


class StoreOrdersIn(BaseModel):
    enabled: bool


@router.put("/stores/{store_id}/orders")
async def set_store_orders(
    store_id: uuid.UUID, body: StoreOrdersIn, tenant_id: str | None = Query(None), user: dict = Depends(auth.current_user)
):
    """Carrito y pedidos de una sucursal (029). Apagado, el chat solo responde preguntas. El en
    línea no se apaga (404). Llega al chat hasta 60 s después (caché de load_store_by_token)."""
    tid = _resolve_tenant(user, tenant_id)
    row = await db.query_one(
        "UPDATE stores SET orders_enabled = %s WHERE id = %s AND tenant_id = %s AND kind = 'tienda'"
        " RETURNING orders_enabled",
        (body.enabled, store_id, tid),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    return row


class InvoiceIn(BaseModel):
    enabled: bool


@router.put("/invoice")
async def set_invoice(body: InvoiceIn, tenant_id: str | None = Query(None), user: dict = Depends(auth.current_user)):
    """Factura en el carrito, prendida o apagada para todas las sucursales y el en línea del
    tenant (027_factura.sql). Llega al chat hasta 60 s después (caché de load_store_by_token)."""
    tid = _resolve_tenant(user, tenant_id)
    row = await db.query_one(
        "UPDATE tenants SET invoice_enabled = %s WHERE id = %s RETURNING invoice_enabled", (body.enabled, tid)
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.put("")
async def update_branding(
    body: BrandingIn,
    tenant_id: str | None = Query(None),
    user: dict = Depends(auth.current_user),
):
    tid = _resolve_tenant(user, tenant_id)
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(422, "no llegó ningún campo")
    sets = ", ".join(f"{k} = %s" for k in fields)
    row = await db.query_one(
        f"UPDATE tenants SET {sets} WHERE id = %s RETURNING {', '.join(BRAND_FIELDS)}",
        (*fields.values(), tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


class NetPayIn(BaseModel):
    secret_key: str = Field(min_length=8, max_length=200)


@router.put("/netpay")
async def set_netpay(
    body: NetPayIn,
    tenant_id: str | None = Query(None),
    user: dict = Depends(auth.current_user),
):
    """Guarda la llave secreta de NetPay del tenant (cifrada) y registra con ella la URL
    de aviso de pagos — si NetPay la rechaza, no se guarda (400). La llave nunca se
    regresa: solo `netpay_key_hint`. El botón «Pagar ahora con tarjeta» aparece en el
    chat de todas sus sucursales hasta 60 s después (caché de load_store_by_token)."""
    tid = _resolve_tenant(user, tenant_id)
    key = body.secret_key.strip()  # al copiar del portal se cuela un espacio o salto de línea
    if not key or any(c.isspace() for c in key):
        raise HTTPException(400, "La llave no puede llevar espacios")
    # Un solo backend para todos los tenants; el tenant va en la ruta del aviso. En local
    # se cambia por la URL del túnel (NetPay no llega a localhost).
    api_url = os.getenv("API_PUBLIC_URL", "https://api.altavision.ai")
    try:
        cifrada = netpay.cifrar(key)
        await netpay.registrar_webhook(key, f"{api_url.rstrip('/')}/public/netpay/{tid}")
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except netpay.NetPayError as e:
        log.warning("netpay registrar_webhook tenant=%s: %s", tid, e)
        if e.status is None or e.status >= 500:
            raise HTTPException(502, "NetPay no respondió. Intenta de nuevo en unos minutos.")
        raise HTTPException(400, "NetPay rechazó la llave. Revisa que sea la llave privada (sk_netpay_…) de Checkout.")
    row = await db.query_one(
        "UPDATE tenants SET netpay_secret = %s, netpay_key_hint = %s WHERE id = %s"
        " RETURNING netpay_key_hint",
        (cifrada, key[-4:], tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.delete("/netpay")
async def delete_netpay(tenant_id: str | None = Query(None), user: dict = Depends(auth.current_user)):
    """Quita la llave: el chat de sus sucursales vuelve a ofrecer solo pagar en mostrador.
    Las órdenes ya pagadas no cambian; un link abierto que se pague después ya no se podrá
    confirmar."""
    tid = _resolve_tenant(user, tenant_id)
    row = await db.query_one(
        "UPDATE tenants SET netpay_secret = NULL, netpay_key_hint = NULL WHERE id = %s"
        " RETURNING netpay_key_hint",
        (tid,),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


@router.post("/logo")
async def upload_logo(
    request: Request,
    tenant_id: str | None = Query(None),
    user: dict = Depends(auth.current_user),
):
    """Body = la imagen cruda (sin multipart, mismo patrón que /api/stores/{id}/catalog
    en M3). El Content-Type del request dice el tipo de imagen."""
    tid = _resolve_tenant(user, tenant_id)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = LOGO_EXT_BY_TYPE.get(content_type)
    if ext is None:
        raise HTTPException(400, f"tipo de imagen no soportado: {content_type or '(vacío)'}")
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_LOGO_BYTES:
        raise HTTPException(413, "el logo pasa de 512KB")

    # Ruta fija por tenant y sin sufijo: reemplazar el logo pisa la misma URL en vez de
    # acumular archivos huérfanos.
    url = await subir_blob(f"branding/{tid}.{ext}", raw, content_type, sufijo=False)

    row = await db.query_one(
        "UPDATE tenants SET brand_logo_url = %s WHERE id = %s RETURNING brand_logo_url",
        (url, tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


if __name__ == "__main__":
    # Self-check offline (sin DB, sin red): el validador de hex y _resolve_tenant.
    import pydantic

    BrandingIn(brand_accent="#e21f26", brand_navbar_bg="#1C2A56")  # mayúsculas OK
    for bad in ("e21f26", "#e21f2", "#e21f266", "red", "#gggggg"):
        try:
            BrandingIn(brand_accent=bad)
            raise SystemExit(f"BrandingIn aceptó un color inválido: {bad}")
        except pydantic.ValidationError:
            pass

    # admin sin tenant (no debería existir, pero blindado igual)
    try:
        _resolve_tenant({"role": "admin", "tenant_id": None}, None)
        raise SystemExit("FALLO: _resolve_tenant aceptó un admin sin tenant")
    except HTTPException as e:
        assert e.status_code == 403
    # admin normal: su propio tenant, con o sin pasarlo explícito
    assert _resolve_tenant({"role": "admin", "tenant_id": "abc"}, None) == "abc"
    assert _resolve_tenant({"role": "admin", "tenant_id": "abc"}, "abc") == "abc"
    # admin normal intentando otro tenant -> 403 (la regla de frontera no se relaja)
    try:
        _resolve_tenant({"role": "admin", "tenant_id": "abc"}, "otro-tenant")
        raise SystemExit("FALLO: un admin pudo pedir el tenant de alguien más")
    except HTTPException as e:
        assert e.status_code == 403
    # superadmin: requiere ?tenant_id=, no tiene uno propio que asumir
    try:
        _resolve_tenant({"role": "superadmin", "tenant_id": None}, None)
        raise SystemExit("FALLO: superadmin sin tenant_id no debió pasar")
    except HTTPException as e:
        assert e.status_code == 400
    assert _resolve_tenant({"role": "superadmin", "tenant_id": None}, "cualquiera") == "cualquiera"

    assert LOGO_EXT_BY_TYPE["image/svg+xml"] == "svg"
    print("branding_routes offline OK")
