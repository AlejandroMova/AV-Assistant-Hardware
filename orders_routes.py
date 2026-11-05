"""Carrito del chat + tablero de órdenes para empleados.

Dos routers en este módulo:
- `public_router` (sin prefix): `POST /public/orders` y `POST /public/cart` — los
  registra el CLIENTE desde chat.html, autenticados por `token` de tienda (mismo
  criterio que /chat en server.py), no por usuario.
- `router` (prefix `/api/orders`): lo usan admin/user/superadmin ya logueados —
  ver, tomar, completar, estadísticas.

Frontera de tenant igual que el resto del proyecto (quoting_routes._tenant): el
tenant sale del usuario, nunca del request — excepto el superadmin, que lo pasa
explícito por ?tenant_id=.

Una orden es un registro comercial, no telemetría — NO va en `events`
(retention.py la borraría a los 180 días; ver el mismo argumento en
003_quoting.sql sobre por qué `quotes` es su propia tabla). `/public/cart` es la
excepción: un "agregar al carrito" SÍ es telemetría (M11, igual que `card_shown`
en agent.py) — va a `events` vía `db.insert_event`, no a `orders`.

Pagar con link (NetPay, netpay.py): `pago="link"` en /public/orders crea el link
antes que la orden; el chat consulta GET /public/orders/{id} hasta que el webhook
(POST /public/netpay/{tenant_id}), ya confirmado con NetPay, pone `paid_at`. La
llave es del tenant (una cuenta NetPay para todas sus sucursales); cada orden sigue
siendo de su sucursal. Una
orden de link sin pagar no sale en el tablero.

Asistente en línea (M14): la misma orden, desde la fila `kind='online'` del tenant, con
`fulfillment` (recoger en una sucursal o envío a domicilio), datos de contacto, dirección,
costo de envío, "necesito factura" y fecha estimada. `en_linea()` valida todo eso contra la
configuración de la tienda (nunca contra lo que diga el cliente). Envío solo con link, y
solo desde el en línea: el chat de sucursal no hace envíos. Los datos personales
(`customer`, `shipping`) nunca salen por /public/*.
El pago con link se prende/apaga y elige proveedor por sucursal y por en línea
(`stores.payment_link`/`payment_provider`, pagos.py); la llave es del tenant. Hoy solo NetPay.

Factura (027_factura.sql): sucursal y en línea, si el admin la prendió (`tenants.invoice_enabled`).
El cliente manda contacto, uso de CFDI, consentimiento y su constancia (PDF o fotos, base64 en
el mismo JSON); `factura()` lo valida y `db.create_order` guarda la orden y los archivos en una
sola transacción. La constancia nunca sale por /public/* ni llega al modelo.
"""
import base64
import binascii
import io
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

import auth
import coupons_routes
import db
import netpay  # solo para su ruta de aviso (/public/netpay); cobrar pasa por pagos.py
import pagos

log = logging.getLogger("altavision.orders")

MAX_ITEMS = 50
# Constancia de situación fiscal: un PDF o fotos de sus hojas (chat.html las reduce antes).
MAX_ARCHIVOS_FACTURA = 5
MAX_BYTES_ARCHIVO = 5 * 1024 * 1024
MAX_BYTES_FACTURA = 10 * 1024 * 1024
# El tipo sale de los primeros bytes, no de lo que diga el navegador.
TIPOS_FACTURA = ((b"%PDF-", "application/pdf"), (b"\xff\xd8\xff", "image/jpeg"),
                 (b"\x89PNG\r\n\x1a\n", "image/png"))

public_router = APIRouter()
router = APIRouter(prefix="/api/orders")


class OrderItemIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=99)


def _solo_digitos(v: str) -> str:
    return re.sub(r"\D", "", v or "")


class CustomerIn(BaseModel):
    """Quién compra en el asistente en línea. Teléfono de 10 dígitos (México), sin
    importar cómo lo escriba ("614 123 4567", "(614)1234567")."""
    nombre: str = Field(min_length=2, max_length=120)
    telefono: str
    correo: str = Field(max_length=200)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v):
        return v.strip()

    @field_validator("telefono")
    @classmethod
    def _telefono(cls, v):
        d = _solo_digitos(v)
        if len(d) != 10:
            raise ValueError("el teléfono debe tener 10 dígitos")
        return d

    @field_validator("correo")
    @classmethod
    def _correo(cls, v):
        v = v.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("correo no válido")
        return v


class ShippingIn(BaseModel):
    """Dirección de envío (México). Sin integración de paquetería: la tienda la lee en
    Pedidos en línea y envía a mano."""
    recibe: str = Field(min_length=2, max_length=120)
    calle: str = Field(min_length=1, max_length=200)
    num_ext: str = Field(min_length=1, max_length=20)
    num_int: str | None = Field(None, max_length=20)
    colonia: str = Field(min_length=1, max_length=120)
    cp: str
    municipio: str = Field(min_length=1, max_length=120)
    estado: str = Field(min_length=1, max_length=60)
    referencias: str | None = Field(None, max_length=300)

    @field_validator("cp")
    @classmethod
    def _cp(cls, v):
        if not re.fullmatch(r"\d{5}", (v or "").strip()):
            raise ValueError("el código postal debe tener 5 dígitos")
        return v.strip()


class InvoiceFileIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    data: str = Field(max_length=MAX_BYTES_ARCHIVO * 4 // 3 + 4)  # base64


class OrderIn(BaseModel):
    token: str
    session_id: str | None = None
    items: list[OrderItemIn] = Field(min_length=1, max_length=MAX_ITEMS)
    coupon: str | None = Field(None, max_length=40)
    pago: Literal["mostrador", "link"] = "mostrador"
    # M14, solo el asistente en línea:
    fulfillment: Literal["recoger", "envio"] = "recoger"
    pickup_store_id: str | None = None
    customer: CustomerIn | None = None
    shipping: ShippingIn | None = None
    # Factura, sucursal y en línea (027_factura.sql). En la sucursal, `customer` solo va con ella.
    needs_invoice: bool = False
    cfdi_use: str | None = Field(None, max_length=100)
    invoice_consent: bool = False
    invoice_files: list[InvoiceFileIn] = Field(default_factory=list, max_length=MAX_ARCHIVOS_FACTURA)


class CartAddIn(BaseModel):
    token: str
    session_id: str = Field(min_length=1)
    sku: str = Field(min_length=1, max_length=64)
    # Cuántas lleva ahora de ese sku (va en events.results_count). `ajuste`: cambió la cantidad
    # con +/- (kind 'cart_qty', para no inflar "más agregados al carrito" de la analítica).
    qty: int | None = Field(None, ge=0, le=99999)
    ajuste: bool = False


def build_lines(catalog_by_sku: dict, items: list[OrderItemIn], sin_precios: bool = False) -> list[dict]:
    """Materializa las líneas del carrito. El cliente manda sku+qty; nombre y
    precio SIEMPRE salen del catálogo — mismo contrato que show_product_card
    (agent.py) y quoting_agent.build_lines, y por el mismo bug real: no confiar en
    que un cliente (o un LLM) transcriba un precio con fidelidad perfecta.

    sku desconocido o sin precio -> ValueError, la orden entera se rechaza (422). Con
    `sin_precios` (prototipo Américas) el chat no distingue un producto sin precio: entra con $0
    y el vendedor lo cotiza."""
    out = []
    for item in items:
        row = catalog_by_sku.get(item.sku)
        if row is None:
            raise ValueError(f"sku desconocido: {item.sku}")
        price = row.get("price")
        if not isinstance(price, (int, float)):
            if not sin_precios:
                raise ValueError(f"sku sin precio: {item.sku}")
            price = 0.0
        out.append({
            "sku": item.sku,
            "name": row.get("name") or item.sku,
            "price": float(price),
            "qty": item.qty,
        })
    return out


def _total(lines: list[dict]) -> float:
    return round(sum(l["price"] * l["qty"] for l in lines), 2)


def en_linea(store, body: OrderIn, productos: float, hoy: date) -> dict:
    """Los campos extra de la orden (columnas de `orders`) según el canal. `productos` = lo que
    se cobra de productos, ya con el cupón (el envío gratis se mide contra eso). Todo sale
    de la configuración de la tienda (`store.online`, db._online_config); del cliente solo
    se toma qué eligió y sus datos. ValueError -> 422.

    Sucursal: nada de esto aplica — y un envío desde una sucursal se rechaza en vez de
    ignorarse, para que un chat.html viejo o un curl no cree un pedido que nadie va a enviar.
    ponytail: la fecha estimada cuenta días naturales, sin fines de semana ni festivos."""
    if store.channel != "online":
        # Los datos de contacto solo con factura (factura() los guarda).
        if body.fulfillment != "recoger" or body.shipping or (body.customer and not body.needs_invoice):
            raise ValueError("Los envíos y datos de entrega son solo del asistente en línea")
        return {}
    cfg = store.online
    if body.customer is None:
        raise ValueError("Faltan tus datos de contacto")
    extra = {"fulfillment": body.fulfillment, "customer": body.customer.model_dump()}
    if body.fulfillment == "envio":
        if not cfg["shipping"]:
            raise ValueError("Esta tienda no hace envíos")
        if body.pago != "link" and not store.sin_precios:
            raise ValueError("Los envíos solo se pagan con tarjeta")
        if body.shipping is None:
            raise ValueError("Falta la dirección de envío")
        gratis = cfg["free_shipping_from"] is not None and productos >= cfg["free_shipping_from"]
        extra.update(shipping=body.shipping.model_dump(), pickup_store_id=None,
                     shipping_cost=0.0 if gratis or store.sin_precios else cfg["shipping_cost"])
        dias = cfg["shipping_days"]
    else:
        ids = [s["id"] for s in cfg["pickup_stores"]]
        if not ids:
            raise ValueError("Esta tienda todavía no tiene sucursales para recoger")
        # Sucursal fija: la de la configuración, diga lo que diga el cliente.
        sucursal = ids[0] if cfg["pickup_mode"] == "fija" else body.pickup_store_id
        if sucursal not in ids:
            raise ValueError("Elige en qué sucursal recoges")
        extra.update(shipping=None, pickup_store_id=sucursal, shipping_cost=0.0)
        dias = cfg["pickup_days"]
    # Sin precios (prototipo Américas) la fecha la da el vendedor en la llamada.
    if not store.sin_precios:
        extra.update(eta_from=hoy + timedelta(days=dias[0]), eta_to=hoy + timedelta(days=dias[1]))
    return extra


def factura(store, body: OrderIn) -> tuple[dict, list[dict]]:
    """Columnas de factura de la orden + los archivos de la constancia, ya decodificados.
    Sin factura no acepta nada de esto. Con factura, todo es obligatorio. ValueError -> 422."""
    if not body.needs_invoice:
        if body.cfdi_use or body.invoice_consent or body.invoice_files:
            raise ValueError("Los datos de factura solo van si pides factura")
        return {}, []
    # El chat esconde la casilla si está apagado, pero cachea 60 s: se revisa aquí también.
    if not store.invoice:
        raise ValueError("Esta tienda no está recibiendo solicitudes de factura")
    if body.customer is None:
        raise ValueError("Faltan tus datos de contacto")
    uso = (body.cfdi_use or "").strip()
    if not uso:
        raise ValueError("Elige el uso de CFDI")
    if not body.invoice_consent:
        raise ValueError("Acepta que usemos tu constancia para emitir tu factura")
    if not body.invoice_files:
        raise ValueError("Sube tu constancia de situación fiscal")
    archivos = []
    for f in body.invoice_files:
        try:
            raw = base64.b64decode(f.data, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("No se pudo leer tu constancia. Vuelve a subirla.")
        tipo = next((t for magia, t in TIPOS_FACTURA if raw.startswith(magia)), None)
        if tipo is None:
            raise ValueError("La constancia debe ser PDF o foto (JPG o PNG)")
        if len(raw) > MAX_BYTES_ARCHIVO:
            raise ValueError("Cada archivo de la constancia debe pesar menos de 5 MB")
        archivos.append({"name": f.name.strip(), "content_type": tipo, "content": raw})
    if sum(len(a["content"]) for a in archivos) > MAX_BYTES_FACTURA:
        raise ValueError("Tu constancia pesa más de 10 MB en total")
    return {"needs_invoice": True, "customer": body.customer.model_dump(), "cfdi_use": uso,
            "invoice_consent_at": datetime.now(timezone.utc)}, archivos


@public_router.post("/public/orders", status_code=201)
async def create_order(body: OrderIn, request: Request):
    store, suspended = await db.load_store_by_token(body.token)
    if suspended:
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    if not store.orders:
        raise HTTPException(403, "Esta tienda no recibe pedidos por el chat")
    # Prototipo Américas: no se cobra en el chat; el cupón se ignora (enseña montos).
    if store.sin_precios and body.pago == "link":
        raise HTTPException(409, "Esta tienda no tiene pago con tarjeta")
    try:
        lines = build_lines(store.catalog_by_sku, body.items, store.sin_precios)
    except ValueError as e:
        raise HTTPException(422, str(e))
    subtotal = _total(lines)
    hoy = coupons_routes.hoy(store.timezone)
    coupon, discount = None, 0.0
    if body.coupon and not store.sin_precios:
        coupon = await coupons_routes.buscar(store.id, body.coupon)
        try:
            discount = coupons_routes.descuento(coupon, lines, hoy)
        except ValueError as e:
            # 409 y no 422: chat.html distingue "el cupón ya no aplica" (lo quita y
            # avisa) de un carrito inválido.
            raise HTTPException(409, str(e))
    try:
        extra = en_linea(store, body, round(subtotal - discount, 2), hoy)
        datos_factura, archivos = factura(store, body)
    except ValueError as e:
        raise HTTPException(422, str(e))
    extra.update(datos_factura)
    # El cupón descuenta productos; el envío se suma después.
    total = round(subtotal - discount + extra.get("shipping_cost", 0.0), 2)
    order_id, session, pay_url = None, None, None
    pago = "acordar" if store.sin_precios and store.channel == "online" else body.pago
    if body.pago == "link":
        # El link va ANTES que la orden: si el proveedor falla no se gasta folio ni cupón.
        order_id = str(uuid.uuid4())
        chat = _origen_del_chat(request.headers.get("origin"))
        session, pay_url = await _crear_link(store, chat, body.token, order_id, total)
    try:
        row = await db.create_order(
            store.id, body.session_id, lines, total, coupon, discount,
            order_id=order_id, payment=pago, netpay_session_id=session, extra=extra,
            files=archivos,
        )
    except LookupError as e:
        raise HTTPException(409, str(e))
    if store.sin_precios:  # sin montos ni fechas hacia el chat
        return {"id": str(row["id"]), "number": row["number"], "fulfillment": extra.get("fulfillment", "recoger")}
    return {"id": str(row["id"]), "number": row["number"], "total": float(row["total"]),
            "discount": float(row["discount"]), "pay_url": pay_url,
            "fulfillment": extra.get("fulfillment", "recoger"),
            "shipping_cost": extra.get("shipping_cost", 0.0),
            "eta_from": extra.get("eta_from"), "eta_to": extra.get("eta_to")}


def _origen_del_chat(origin: str | None) -> str:
    """De dónde se hizo la orden: el chat de cada cliente vive en su subdominio
    (<slug>.altavision.ai, localhost:3000 en local), así que no hay una sola URL de chat.
    El navegador manda `Origin` solo (chat y API son dominios distintos). Se rearma con
    esquema + host para que no se cuele una ruta; quien lo falsee con curl solo se
    redirige a sí mismo."""
    partes = urlsplit(origin or "")
    if partes.scheme not in ("http", "https") or not partes.netloc:
        raise HTTPException(400, "Falta el origen del chat")
    return f"{partes.scheme}://{partes.netloc}"


async def _crear_link(store, chat: str, token: str, order_id: str, total: float) -> tuple[str, str]:
    row = await db.query_one(
        "SELECT s.payment_link, s.payment_provider, t.netpay_secret FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.id = %s",
        (store.id,),
    )
    # payment_link apagado en Marca: el chat ya esconde el botón, pero no se confía en eso
    # (ni en la caché de 60 s de load_store_by_token).
    secreto = pagos.llave(row) if row and row["payment_link"] else None
    if secreto is None:
        raise HTTPException(409, "Esta tienda no tiene pago con tarjeta")
    prov = pagos.proveedor(row["payment_provider"])
    # El proveedor regresa al cliente al chat; chat.html lee ?orden= y muestra el ticket.
    # El en línea también tiene token (su fila de stores), así que la misma ruta sirve.
    regreso = f"{chat}/{token}?orden={order_id}"
    try:
        return await prov.crear_link(prov.descifrar(secreto), order_id, total, store.name, regreso)
    except (prov.Error, RuntimeError) as e:
        log.warning("%s crear_link tienda=%s: %s", row["payment_provider"], store.id, e)
        raise HTTPException(502, "No se pudo crear el link de pago. Intenta de nuevo o paga en mostrador.")


def _uuid(valor: str) -> str:
    try:
        return str(uuid.UUID(valor))
    except ValueError:
        raise HTTPException(404, "orden no encontrada")


@public_router.get("/public/orders/{order_id}")
async def order_status(order_id: str, t: str):
    """Lo consulta chat.html (cada pocos segundos) para saber si ya se pagó el link. El id
    es un uuid que solo tiene quien hizo la orden, y no trae datos del cliente (solo
    productos y montos)."""
    store, _ = await db.load_store_by_token(t)
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    row = await db.query_one(
        "SELECT number, total, discount, coupon_code, lines, payment, paid_at IS NOT NULL AS paid,"
        "       fulfillment, shipping_cost, eta_from, eta_to,"  # M14; nunca customer/shipping
        "       (SELECT name FROM stores WHERE id = pickup_store_id) AS pickup_store"
        "  FROM orders WHERE id = %s AND store_id = %s",
        (_uuid(order_id), store.id),
    )
    if row is None:
        raise HTTPException(404, "orden no encontrada")
    if store.sin_precios:
        return {"number": row["number"], "payment": row["payment"], "paid": row["paid"],
                "fulfillment": row["fulfillment"], "pickup_store": row["pickup_store"],
                "lines": [{"sku": l["sku"], "name": l["name"], "qty": l["qty"]} for l in row["lines"]]}
    # lines/discount: el chat arma el ticket aunque NetPay lo regrese a una pestaña nueva
    # (el carrito vivía en memoria de la otra).
    return {**row, "total": float(row["total"]), "discount": float(row["discount"]),
            "shipping_cost": float(row["shipping_cost"])}


@public_router.post("/public/netpay/{tenant_id}")
async def netpay_webhook(tenant_id: str, request: Request):
    """Aviso de NetPay (registrado al guardar la llave del tenant). No viene firmado: lo
    único que se toma del aviso es qué sesión y qué transacción; si se pagó lo decide la
    transacción que regresa NetPay con la llave del tenant (`netpay.pago_valido`). La orden
    se busca entre TODAS las sucursales del tenant: la llave es una para todas.
    Idempotente: NetPay puede mandar el mismo aviso más de una vez."""
    try:
        aviso = await request.json()
    except ValueError:
        return {"ok": True}
    if not isinstance(aviso, dict) or aviso.get("event") != "sessionLink.paid":
        return {"ok": True}
    data = aviso.get("data") or {}
    session, tx_id = data.get("sessionId"), data.get("transactionId")
    if not session or not tx_id:
        return {"ok": True}
    orden = await db.query_one(
        "SELECT o.id, o.number, o.total, o.paid_at, s.name AS store_name, t.netpay_secret FROM orders o"
        " JOIN stores s ON s.id = o.store_id JOIN tenants t ON t.id = s.tenant_id"
        " WHERE t.id = %s AND o.netpay_session_id = %s",
        (_uuid(tenant_id), session),
    )
    if orden is None or orden["paid_at"] is not None or orden["netpay_secret"] is None:
        return {"ok": True}
    try:
        tx = await netpay.transaccion(netpay.descifrar(orden["netpay_secret"]), str(tx_id))
    except (netpay.NetPayError, RuntimeError) as e:
        # 502 y no 200: si NetPay reintenta los avisos, que lo vuelva a mandar.
        log.warning("netpay webhook %s orden=#%s: %s", orden["store_name"], orden["number"], e)
        raise HTTPException(502, "no se pudo confirmar con NetPay")
    if not netpay.pago_valido(tx, str(orden["id"]), float(orden["total"])):
        log.warning("netpay webhook NO confirmado %s orden=#%s status=%s",
                    orden["store_name"], orden["number"], tx.get("status"))
        return {"ok": True}
    try:
        await db.execute(
            "UPDATE orders SET paid_at = now(), netpay_transaction_id = %s"
            " WHERE id = %s AND paid_at IS NULL",
            (str(tx_id), orden["id"]),
        )
    except psycopg.errors.UniqueViolation:
        log.warning("netpay webhook: transacción %s ya pagó otra orden", tx_id)
        return {"ok": True}
    log.info("netpay: orden #%s pagada (%s)", orden["number"], orden["store_name"])
    return {"ok": True}


@public_router.post("/public/cart", status_code=204)
async def add_to_cart(body: CartAddIn):
    """Único punto por el que el backend se entera de un "agregar al carrito" —
    el carrito mismo vive en memoria del navegador (chat.html) y no toca la red
    hasta esto o hasta /public/orders. A diferencia de una orden, este SÍ es
    telemetría (M11): va a `events` vía kind='add_to_cart', para cruzarlo contra
    `card_shown` (agent.py) y sacar "se muestra pero no se agrega"."""
    store, suspended = await db.load_store_by_token(body.token)
    if suspended:
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    if body.sku not in store.catalog_by_sku:
        raise HTTPException(422, f"sku desconocido: {body.sku}")
    await db.insert_event(store.id, body.session_id, "cart_qty" if body.ajuste else "add_to_cart",
                          results_count=body.qty, skus=[body.sku])


async def _tenant_id(user: dict, tenant_id: str | None) -> str:
    """Mismo patrón que quoting_routes._tenant, sin el gate de plan: superadmin
    pasa ?tenant_id= explícito, todos los demás usan el suyo."""
    if user["role"] == "superadmin":
        if not tenant_id:
            raise HTTPException(400, "falta ?tenant_id=")
        return tenant_id
    if tenant_id and tenant_id != user["tenant_id"]:
        raise HTTPException(403, "ese tenant no es el tuyo")
    if not user["tenant_id"]:
        raise HTTPException(403, "usuario sin tenant")
    return user["tenant_id"]


@router.get("/stats")
async def stats(user: dict = Depends(auth.require_admin), tenant_id: str | None = Query(None)):
    # Declarado ANTES de /{order_id}/... — FastAPI matchea en orden y "stats"
    # entraría como order_id (mismo aviso que quoting_routes.py sobre /settings).
    # Por persona: el nombre elegido en el sidebar si lo hubo, si no el correo.
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT coalesce(taken_by_name, taken_by) AS taken_by, count(*) AS taken,"
        "       count(*) FILTER (WHERE status = 'completed') AS completed"
        "  FROM orders o JOIN stores s ON s.id = o.store_id"
        " WHERE s.tenant_id = %s AND taken_by IS NOT NULL"
        " GROUP BY 1 ORDER BY taken DESC",
        (tid,),
    )


# Columnas de una orden para los tableros. `store_name` es dónde se entrega: la sucursal
# de recogida si es del en línea (M14), la propia si es de una sucursal.
# Prototipo Américas: cuándo se le recuerda al vendedor un pedido sin confirmar. Una sola regla,
# para la franja del panel y para la marca de la tarjeta.
RECORDATORIO_MIN = 30
REPETIR_HORAS = 2
_RECORDAR = (
    "(o.payment = 'acordar' AND o.status = 'pending' AND now() >= CASE WHEN o.followup_at IS NULL"
    f" THEN o.created_at + interval '{RECORDATORIO_MIN} minutes'"
    f" ELSE o.followup_at + interval '{REPETIR_HORAS} hours' END)"
)
MOTIVOS_CANCELACION = ("Por el precio", "No había existencia", "Ya no lo necesita", "No se le localizó", "Otro")

_ORDER_COLS = (
    "o.id, o.number, o.lines, o.total, o.coupon_code, o.discount, o.status, o.taken_by, o.taken_by_name,"
    " o.taken_at, o.completed_at, o.created_at, o.payment, o.paid_at, coalesce(ps.name, s.name) AS store_name,"
    " s.kind = 'online' AS en_linea, o.fulfillment, o.customer, o.needs_invoice, o.eta_from, o.eta_to,"
    # Prototipo Américas: seguimiento, cancelación y si toca recordarla.
    " o.followup_at, o.followup_by, o.cancelled_at, o.cancel_reason,"
    f" {_RECORDAR} AS recordar,"
    # Factura: el uso de CFDI y la lista de archivos de la constancia, sin su contenido.
    " o.cfdi_use, (SELECT coalesce(json_agg(json_build_object('id', f.id, 'name', f.name,"
    "   'content_type', f.content_type) ORDER BY f.created_at), '[]')"
    "   FROM order_invoice_files f WHERE f.order_id = o.id) AS invoice_files"
)
_ORDER_FROM = (
    "  FROM orders o JOIN stores s ON s.id = o.store_id"
    "  LEFT JOIN stores ps ON ps.id = o.pickup_store_id"
)


@router.get("")
async def list_orders(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    # Órdenes activas + completadas del último día — el tablero no necesita
    # arrastrar el historial completo (eso es cosa de /stats).
    # M14: los pedidos en línea para recoger también salen aquí (se entregan en el mostrador);
    # los de envío solo en Pedidos en línea, salvo los que confirma un vendedor (prototipo
    # Américas): con esos trabaja desde aquí. Una cancelada ya no se atiende.
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        f"SELECT {_ORDER_COLS}, o.shipping{_ORDER_FROM}"
        " WHERE s.tenant_id = %s AND (o.fulfillment = 'recoger' OR o.payment = 'acordar')"
        "   AND o.status <> 'cancelled'"
        "   AND NOT (o.payment = 'link' AND o.paid_at IS NULL)"  # link sin pagar: aún no existe para el mostrador
        "   AND (o.status <> 'completed' OR o.completed_at >= now() - interval '1 day')"
        " ORDER BY o.created_at",
        (tid,),
    )


async def _pedidos_en_linea(tid: str, from_: str | None, to: str | None) -> tuple[list, str]:
    """Pedidos del asistente en línea en el rango (por fecha de creación, en la zona del en
    línea), los más nuevos primero. Sin los de link sin pagar: igual que en el mostrador,
    no existen hasta que se paga. Regresa (pedidos, zona)."""
    tienda = await db.query_one(
        "SELECT id, timezone FROM stores WHERE tenant_id = %s AND kind = 'online'", (tid,)
    )
    if tienda is None:
        return [], "America/Mexico_City"
    zona = tienda["timezone"]
    hoy = datetime.now(ZoneInfo(zona)).date()
    try:
        hasta = date.fromisoformat(to) if to else hoy
        desde = date.fromisoformat(from_) if from_ else hasta - timedelta(days=30)
    except ValueError:
        raise HTTPException(400, "fecha inválida (usa AAAA-MM-DD)")
    filas = await db.query(
        f"SELECT {_ORDER_COLS}, o.shipping, o.shipping_cost, o.carrier, o.tracking{_ORDER_FROM}"
        " WHERE o.store_id = %s AND NOT (o.payment = 'link' AND o.paid_at IS NULL)"
        "   AND (o.created_at AT TIME ZONE %s)::date BETWEEN %s AND %s"
        " ORDER BY o.created_at DESC",
        (tienda["id"], zona, desde, hasta),
    )
    return filas, zona


@router.get("/online")
async def list_online_orders(
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    from_: str | None = Query(None, alias="from"), to: str | None = None,
):
    """Pedidos en línea (M14). Admin y empleados: los empleados los preparan y envían."""
    tid = await _tenant_id(user, tenant_id)
    filas, zona = await _pedidos_en_linea(tid, from_, to)
    return {"timezone": zona, "orders": filas}


ESTADOS = {"recoger": {"pending": "Nuevo", "taken": "Preparando", "completed": "Entregado"},
           "envio": {"pending": "Nuevo", "taken": "Preparando", "completed": "Enviado"}}
# Prototipo Américas (payment='acordar'): encima de ESTADOS.
ESTADOS_ACORDAR = {"pending": "Sin confirmar", "taken": "Confirmada", "cancelled": "Cancelada"}


def _filas_excel(pedidos: list, zona: str) -> list[list]:
    """Una fila por pedido, en el orden de COLUMNAS_EXCEL. Puro (sin DB) para el self-check."""
    filas = []
    for o in pedidos:
        c = o.get("customer") or {}
        e = o.get("shipping") or {}
        envio = o["fulfillment"] == "envio"
        direccion = ", ".join(x for x in (
            f"{e.get('calle', '')} {e.get('num_ext', '')}".strip() + (f" int. {e['num_int']}" if e.get("num_int") else ""),
            e.get("colonia"), f"CP {e['cp']}" if e.get("cp") else None, e.get("municipio"), e.get("estado"),
        ) if x)
        filas.append([
            o["number"],
            o["created_at"].astimezone(ZoneInfo(zona)).strftime("%Y-%m-%d %H:%M"),
            "Envío" if envio else "Recoger",
            "" if envio else o["store_name"],
            "Por acordar" if o["payment"] == "acordar" else "Pagado" if o["paid_at"] else "Paga en tienda",
            (ESTADOS_ACORDAR if o["payment"] == "acordar" else {}).get(o["status"]) or ESTADOS[o["fulfillment"]][o["status"]],
            o.get("cancel_reason") or "",
            "Sí" if o["needs_invoice"] else "No",
            o.get("cfdi_use") or "",
            c.get("nombre", ""), c.get("telefono", ""), c.get("correo", ""),
            e.get("recibe", ""), direccion, e.get("referencias") or "",
            ", ".join(f"{l['qty']} x {l['name']} ({l['sku']})" for l in o["lines"]),
            float(o["total"]) - float(o["shipping_cost"]) + float(o["discount"]),
            float(o["discount"]), float(o["shipping_cost"]), float(o["total"]),
            o["eta_from"].isoformat() if o["eta_from"] else "",
            o["eta_to"].isoformat() if o["eta_to"] else "",
            o.get("carrier") or "", o.get("tracking") or "",
        ])
    return filas


COLUMNAS_EXCEL = [
    "Folio", "Fecha", "Entrega", "Sucursal de recogida", "Pago", "Estado", "Motivo de cancelación", "Requiere factura", "Uso de CFDI",
    "Cliente", "Teléfono", "Correo", "Recibe", "Dirección", "Referencias", "Productos",
    "Subtotal", "Descuento", "Envío", "Total", "Entrega desde", "Entrega hasta", "Paquetería", "Guía",
]


@router.get("/online.xlsx")
async def export_online_orders(
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    from_: str | None = Query(None, alias="from"), to: str | None = None,
):
    """Los mismos pedidos de /online, en Excel (openpyxl). Declarado antes de /{order_id}/..."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    tid = await _tenant_id(user, tenant_id)
    pedidos, zona = await _pedidos_en_linea(tid, from_, to)
    wb = Workbook()
    ws = wb.active
    ws.title = "Pedidos en línea"
    ws.append(COLUMNAS_EXCEL)
    for fila in _filas_excel(pedidos, zona):
        ws.append(fila)
    for celda in ws[1]:
        celda.font = Font(bold=True)
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return Response(
        out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="pedidos-en-linea.xlsx"'},
    )


@router.get("/{order_id}/invoice-files/{file_id}")
async def invoice_file(
    order_id: uuid.UUID, file_id: uuid.UUID, user: dict = Depends(auth.current_user),
    tenant_id: str | None = Query(None),
):
    """Un archivo de la constancia de situación fiscal. Cualquier usuario del tenant de la orden
    (admin o empleado, decisión del usuario); de otro tenant, 404."""
    tid = await _tenant_id(user, tenant_id)
    row = await db.query_one(
        "SELECT f.name, f.content_type, f.content FROM order_invoice_files f"
        " JOIN orders o ON o.id = f.order_id JOIN stores s ON s.id = o.store_id"
        " WHERE f.id = %s AND f.order_id = %s AND s.tenant_id = %s",
        (file_id, order_id, tid),
    )
    if row is None:
        raise HTTPException(404, "archivo no encontrado")
    # Solo ASCII: el header va en latin-1 y un nombre con emoji tumbaría la respuesta.
    nombre = re.sub(r"[^\w.\- ]", "_", row["name"], flags=re.ASCII) or "constancia"
    return Response(bytes(row["content"]), media_type=row["content_type"],
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


class TakeIn(BaseModel):
    # Quién del correo compartido la toma (selector del sidebar). Opcional.
    operador: str | None = Field(None, max_length=60)


async def _operador(user: dict, nombre: str | None) -> str | None:
    """Si el correo tiene nombres, escoger uno es obligatorio (decisión del usuario); sin
    nombres, se actúa con el correo como siempre."""
    lista = (await db.query_one("SELECT operadores FROM users WHERE email = %s", (user["email"],)) or {}).get("operadores")
    if lista and nombre not in lista:
        raise HTTPException(409, "Elige quién está usando la cuenta (abajo a la izquierda)")
    return nombre


class CancelIn(TakeIn):
    motivo: Literal[MOTIVOS_CANCELACION]


@router.get("/reminders")
async def reminders(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    """Prototipo Américas: las órdenes por las que hay que avisarle al vendedor en el panel."""
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT o.id, o.number, o.customer->>'nombre' AS nombre FROM orders o"
        " JOIN stores s ON s.id = o.store_id"
        f" WHERE s.tenant_id = %s AND {_RECORDAR} ORDER BY o.created_at",
        (tid,),
    )


@router.post("/{order_id}/followup")
async def follow_up(
    order_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    body: TakeIn | None = None,
):
    """«Ya llamé, sigue sin confirmar»: guarda quién y cuándo, y el aviso regresa en REPETIR_HORAS."""
    tid = await _tenant_id(user, tenant_id)
    nombre = await _operador(user, body and body.operador)
    row = await db.query_one(
        "UPDATE orders o SET followup_at = now(), followup_by = coalesce(%s, %s)"
        " FROM stores s WHERE o.id = %s AND o.store_id = s.id AND s.tenant_id = %s"
        "   AND o.payment = 'acordar' AND o.status = 'pending'"
        " RETURNING o.id, o.number, o.followup_at, o.followup_by",
        (nombre, user["email"], order_id, tid),
    )
    if row is None:
        raise HTTPException(409, "Esta orden ya se atendió")
    return row


@router.post("/{order_id}/cancel")
async def cancel_order(
    order_id: str, body: CancelIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """El cliente canceló. Cualquier vendedor del tenant: el cliente le habla a quien sea. Solo
    pedidos que confirma un vendedor y que no se han entregado; el WHERE evita la carrera."""
    tid = await _tenant_id(user, tenant_id)
    nombre = await _operador(user, body.operador)
    row = await db.query_one(
        "UPDATE orders o SET status = 'cancelled', cancelled_at = now(), cancelled_by = coalesce(%s, %s), cancel_reason = %s"
        " FROM stores s WHERE o.id = %s AND o.store_id = s.id AND s.tenant_id = %s"
        "   AND o.payment = 'acordar' AND o.status IN ('pending', 'taken')"
        " RETURNING o.id, o.number, o.status, o.cancel_reason",
        (nombre, user["email"], body.motivo, order_id, tid),
    )
    if row is None:
        raise HTTPException(409, "Esta orden ya no se puede cancelar")
    return row


@router.post("/{order_id}/take")
async def take_order(
    order_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    body: TakeIn | None = None,
):
    # El WHERE status='pending' en el UPDATE es lo que evita la carrera entre dos
    # empleados dándole "tomar" al mismo tiempo — el mismo argumento de
    # db.create_quote sobre por qué el chequeo va DENTRO del UPDATE.
    # El nombre solo se guarda si sigue en la lista de ese correo: la cookie del
    # dispositivo puede traer uno que el admin ya renombró o borró.
    tid = await _tenant_id(user, tenant_id)
    nombre = await _operador(user, body and body.operador)
    row = await db.query_one(
        "UPDATE orders o SET status = 'taken', taken_by = %(e)s, taken_at = now(),"
        " taken_by_name = (SELECT %(n)s::text FROM users WHERE email = %(e)s AND %(n)s = ANY(operadores))"
        " FROM stores s WHERE o.id = %(id)s AND o.store_id = s.id AND s.tenant_id = %(t)s"
        "   AND o.status = 'pending'"
        " RETURNING o.id, o.number, o.status, o.taken_by, o.taken_by_name",
        {"e": user["email"], "n": nombre, "id": order_id, "t": tid},
    )
    if row is None:
        exists = await db.query_one(
            "SELECT 1 FROM orders o JOIN stores s ON s.id = o.store_id"
            " WHERE o.id = %s AND s.tenant_id = %s",
            (order_id, tid),
        )
        raise HTTPException(404 if exists is None else 409,
                             "orden no encontrada" if exists is None else "ya la tomó alguien más")
    return row


class CompleteIn(BaseModel):
    # M14: al marcar "Enviado" un pedido de envío, paquetería y guía opcionales.
    carrier: str | None = Field(None, max_length=60)
    tracking: str | None = Field(None, max_length=80)


@router.post("/{order_id}/complete")
async def complete_order(
    order_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
    body: CompleteIn | None = None,
):
    # Un user solo completa lo que él tomó; un admin/superadmin completa
    # cualquiera (mismo criterio de "el admin también puede tomar/completar").
    tid = await _tenant_id(user, tenant_id)
    is_admin = user["role"] in ("admin", "superadmin")
    row = await db.query_one(
        "UPDATE orders o SET status = 'completed', completed_at = now(),"
        " carrier = %s, tracking = %s"
        " FROM stores s WHERE o.id = %s AND o.store_id = s.id AND s.tenant_id = %s"
        "   AND o.status = 'taken' AND (o.taken_by = %s OR %s)"
        " RETURNING o.id, o.number, o.status",
        ((body and (body.carrier or "").strip()) or None, (body and (body.tracking or "").strip()) or None,
         order_id, tid, user["email"], is_admin),
    )
    if row is None:
        exists = await db.query_one(
            "SELECT 1 FROM orders o JOIN stores s ON s.id = o.store_id"
            " WHERE o.id = %s AND s.tenant_id = %s",
            (order_id, tid),
        )
        raise HTTPException(404 if exists is None else 409,
                             "orden no encontrada" if exists is None else "esa orden no está lista para completar")
    return row


if __name__ == "__main__":
    # Self-check offline (sin DB): build_lines toma precio/nombre del catálogo,
    # nunca del cliente, y rechaza sku desconocido o sin precio.
    import pydantic

    catalog_by_sku = {
        "PT-1": {"sku": "PT-1", "name": "Pintura blanca", "price": 250.0},
        "SIN-PRECIO": {"sku": "SIN-PRECIO", "name": "x", "price": None},
    }

    items = [OrderItemIn(sku="PT-1", qty=2)]
    lines = build_lines(catalog_by_sku, items)
    assert lines == [{"sku": "PT-1", "name": "Pintura blanca", "price": 250.0, "qty": 2}], lines
    assert _total(lines) == 500.0

    for bad_items in ([OrderItemIn(sku="NO-EXISTE", qty=1)],
                       [OrderItemIn(sku="SIN-PRECIO", qty=1)]):
        try:
            build_lines(catalog_by_sku, bad_items)
            raise SystemExit(f"build_lines aceptó algo inválido: {bad_items}")
        except ValueError:
            pass

    for bad in ({"sku": "x", "qty": 0}, {"sku": "x", "qty": 100}, {"sku": "", "qty": 1}):
        try:
            OrderItemIn(**bad)
            raise SystemExit(f"OrderItemIn aceptó algo inválido: {bad}")
        except pydantic.ValidationError:
            pass

    try:
        OrderIn(token="t", items=[])
        raise SystemExit("OrderIn aceptó un carrito vacío")
    except pydantic.ValidationError:
        pass

    # El regreso de NetPay sale del Origin del chat de cada cliente.
    assert _origen_del_chat("https://ferre.altavision.ai") == "https://ferre.altavision.ai"
    assert _origen_del_chat("http://localhost:3000") == "http://localhost:3000"
    assert _origen_del_chat("https://ferre.altavision.ai/x?y") == "https://ferre.altavision.ai"
    for malo in (None, "", "null", "javascript:alert(1)", "ftp://x"):
        try:
            _origen_del_chat(malo)
            raise SystemExit(f"_origen_del_chat aceptó {malo!r}")
        except HTTPException:
            pass

    # Pago: mostrador por default (chat.html viejo no lo manda); solo dos valores.
    assert OrderIn(token="t", items=items).pago == "mostrador"
    assert OrderIn(token="t", items=items, pago="link").pago == "link"
    try:
        OrderIn(token="t", items=items, pago="efectivo")
        raise SystemExit("OrderIn aceptó un pago desconocido")
    except pydantic.ValidationError:
        pass

    # M11 — CartAddIn: mismos límites de sku que OrderItemIn, más session_id
    # obligatorio (sin él, add_to_cart no se puede cruzar con card_shown).
    CartAddIn(token="t", session_id="s1", sku="PT-1")
    for bad in ({"token": "t", "session_id": "s1", "sku": ""},
                {"token": "t", "session_id": "s1", "sku": "x" * 65},
                {"token": "t", "session_id": "", "sku": "PT-1"}):
        try:
            CartAddIn(**bad)
            raise SystemExit(f"CartAddIn aceptó algo inválido: {bad}")
        except pydantic.ValidationError:
            pass

    # M14 — en_linea: todo sale de la configuración, nada del cliente.
    from types import SimpleNamespace

    cfg = {"pickup_mode": "elige", "pickup_stores": [{"id": "A"}, {"id": "B"}], "pickup_days": [0, 1],
           "shipping": True, "shipping_cost": 99.0, "free_shipping_from": 1000.0, "shipping_days": [2, 5]}
    online = SimpleNamespace(channel="online", online=cfg, sin_precios=False)
    tienda = SimpleNamespace(channel="tienda", online={})
    cliente = {"nombre": "Ana", "telefono": "(614) 123-4567", "correo": "ana@x.mx"}
    casa = {"recibe": "Ana", "calle": "Juárez", "num_ext": "10", "colonia": "Centro", "cp": "31000",
            "municipio": "Chihuahua", "estado": "Chihuahua"}
    hoy = date(2026, 10, 5)

    def pedido(**kw):
        return OrderIn(token="t", items=items, **kw)

    assert en_linea(tienda, pedido(), 500, hoy) == {}
    # Sucursal con factura: el contacto sí pasa (lo guarda factura()).
    assert en_linea(tienda, pedido(customer=cliente, needs_invoice=True), 500, hoy) == {}
    for malo in (pedido(fulfillment="envio", pago="link", shipping=casa), pedido(customer=cliente)):
        try:
            en_linea(tienda, malo, 500, hoy)
            raise SystemExit("una sucursal aceptó datos de entrega")
        except ValueError:
            pass

    x = en_linea(online, pedido(customer=cliente, pickup_store_id="B"), 500, hoy)
    assert x["pickup_store_id"] == "B" and x["shipping_cost"] == 0
    assert x["customer"]["telefono"] == "6141234567"
    assert (x["eta_from"], x["eta_to"]) == (date(2026, 10, 5), date(2026, 10, 6))
    # Fija: la sucursal de la configuración aunque el cliente mande otra.
    fija = SimpleNamespace(channel="online", online={**cfg, "pickup_mode": "fija", "pickup_stores": [{"id": "A"}]}, sin_precios=False)
    assert en_linea(fija, pedido(customer=cliente, pickup_store_id="B"), 500, hoy)["pickup_store_id"] == "A"

    x = en_linea(online, pedido(customer=cliente, fulfillment="envio", pago="link", shipping=casa), 500, hoy)
    assert x["shipping_cost"] == 99.0 and x["pickup_store_id"] is None and x["eta_to"] == date(2026, 10, 10)
    assert en_linea(online, pedido(customer=cliente, fulfillment="envio", pago="link", shipping=casa),
                    1000, hoy)["shipping_cost"] == 0.0, "envío gratis desde $1000"
    sin_envio = SimpleNamespace(channel="online", online={**cfg, "shipping": False}, sin_precios=False)
    for tienda_, malo in (
        (online, pedido(fulfillment="envio", pago="link", shipping=casa)),                    # sin datos
        (online, pedido(customer=cliente, fulfillment="envio", shipping=casa)),               # envío en mostrador
        (online, pedido(customer=cliente, fulfillment="envio", pago="link")),                 # sin dirección
        (online, pedido(customer=cliente, pickup_store_id="Z")),                              # sucursal ajena
        (sin_envio, pedido(customer=cliente, fulfillment="envio", pago="link", shipping=casa)),
    ):
        try:
            en_linea(tienda_, malo, 500, hoy)
            raise SystemExit(f"en_linea aceptó {malo}")
        except ValueError:
            pass
    for malo in ({**cliente, "telefono": "123"}, {**cliente, "correo": "ana"}):
        try:
            CustomerIn(**malo)
            raise SystemExit(f"CustomerIn aceptó {malo}")
        except pydantic.ValidationError:
            pass
    try:
        ShippingIn(**{**casa, "cp": "3100"})
        raise SystemExit("ShippingIn aceptó un CP de 4 dígitos")
    except pydantic.ValidationError:
        pass

    # Factura: todo obligatorio, el tipo sale de los bytes, y solo con el interruptor prendido.
    b64 = lambda raw: base64.b64encode(raw).decode()
    pdf = {"name": "csf.pdf", "data": b64(b"%PDF-1.4 hola")}
    foto = {"name": "hoja1.jpg", "data": b64(b"\xff\xd8\xff\xe0 foto")}
    con_factura = SimpleNamespace(channel="tienda", invoice=True)
    sin_factura = SimpleNamespace(channel="tienda", invoice=False)
    completo = dict(customer=cliente, needs_invoice=True, cfdi_use=" G03 - Gastos en general ",
                    invoice_consent=True, invoice_files=[pdf, foto])
    assert factura(con_factura, pedido()) == ({}, [])
    datos, archivos = factura(con_factura, pedido(**completo))
    assert datos["needs_invoice"] and datos["cfdi_use"] == "G03 - Gastos en general"
    assert datos["customer"]["telefono"] == "6141234567" and datos["invoice_consent_at"]
    assert [a["content_type"] for a in archivos] == ["application/pdf", "image/jpeg"]
    assert archivos[0]["content"] == b"%PDF-1.4 hola"
    for tienda_, malo in (
        (sin_factura, completo),                                        # apagado por el admin
        (con_factura, {**completo, "customer": None}),
        (con_factura, {**completo, "cfdi_use": "  "}),
        (con_factura, {**completo, "invoice_consent": False}),
        (con_factura, {**completo, "invoice_files": []}),
        (con_factura, {**completo, "invoice_files": [{"name": "x.exe", "data": b64(b"MZ\x90")}]}),
        (con_factura, {**completo, "invoice_files": [{"name": "x.pdf", "data": "no es base64!"}]}),
        (con_factura, {**completo, "invoice_files": [{"name": "x.pdf", "data": b64(b"%PDF-" + b"0" * MAX_BYTES_ARCHIVO)}]}),
        (con_factura, {**completo, "invoice_files": [{"name": f"{i}.pdf", "data": b64(b"%PDF-" + b"0" * (4 * 1024 * 1024))} for i in range(3)]}),
        (con_factura, {"cfdi_use": "G03"}),                             # datos sin pedir factura
        (con_factura, {"invoice_files": [pdf]}),
    ):
        try:
            factura(tienda_, pedido(**malo))
            raise SystemExit(f"factura aceptó {str(malo)[:200]}")
        except ValueError:
            pass
    try:
        pedido(**{**completo, "invoice_files": [pdf] * (MAX_ARCHIVOS_FACTURA + 1)})
        raise SystemExit("OrderIn aceptó más de 5 archivos")
    except pydantic.ValidationError:
        pass

    # Excel: una fila por pedido, alineada con las columnas.
    from datetime import timezone as tz
    fila = _filas_excel([{
        "number": 7, "created_at": datetime(2026, 10, 5, 18, 0, tzinfo=tz.utc), "fulfillment": "envio",
        "store_name": "En línea", "paid_at": datetime(2026, 10, 5, tzinfo=tz.utc), "status": "completed", "payment": "link",
        "needs_invoice": True, "cfdi_use": "G01 - Adquisición de mercancías",
        "customer": x["customer"], "shipping": {**casa, "num_int": "B"},
        "lines": [{"sku": "PT-1", "name": "Pintura", "qty": 2, "price": 250.0}],
        "total": 549.0, "shipping_cost": 99.0, "discount": 50.0,
        "eta_from": date(2026, 10, 7), "eta_to": date(2026, 10, 10), "carrier": "DHL", "tracking": "123",
    }], "America/Chihuahua")[0]
    assert len(fila) == len(COLUMNAS_EXCEL)
    d = dict(zip(COLUMNAS_EXCEL, fila))
    assert d["Fecha"] == "2026-10-05 12:00" and d["Entrega"] == "Envío" and d["Estado"] == "Enviado"
    assert d["Requiere factura"] == "Sí" and d["Subtotal"] == 500.0 and d["Envío"] == 99.0
    assert d["Uso de CFDI"] == "G01 - Adquisición de mercancías"
    assert d["Dirección"] == "Juárez 10 int. B, Centro, CP 31000, Chihuahua, Chihuahua", d["Dirección"]

    print("orders_routes offline OK")
