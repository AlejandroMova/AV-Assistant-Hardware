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
"""
import logging
import uuid
from typing import Literal
from urllib.parse import urlsplit

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import auth
import coupons_routes
import db
import netpay

log = logging.getLogger("altavision.orders")

MAX_ITEMS = 50

public_router = APIRouter()
router = APIRouter(prefix="/api/orders")


class OrderItemIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=99)


class OrderIn(BaseModel):
    token: str
    session_id: str | None = None
    items: list[OrderItemIn] = Field(min_length=1, max_length=MAX_ITEMS)
    coupon: str | None = Field(None, max_length=40)
    pago: Literal["mostrador", "link"] = "mostrador"


class CartAddIn(BaseModel):
    token: str
    session_id: str = Field(min_length=1)
    sku: str = Field(min_length=1, max_length=64)


def build_lines(catalog_by_sku: dict, items: list[OrderItemIn]) -> list[dict]:
    """Materializa las líneas del carrito. El cliente manda sku+qty; nombre y
    precio SIEMPRE salen del catálogo — mismo contrato que show_product_card
    (agent.py) y quoting_agent.build_lines, y por el mismo bug real: no confiar en
    que un cliente (o un LLM) transcriba un precio con fidelidad perfecta.

    sku desconocido o sin precio -> ValueError, la orden entera se rechaza (422)."""
    out = []
    for item in items:
        row = catalog_by_sku.get(item.sku)
        if row is None:
            raise ValueError(f"sku desconocido: {item.sku}")
        price = row.get("price")
        if not isinstance(price, (int, float)):
            raise ValueError(f"sku sin precio: {item.sku}")
        out.append({
            "sku": item.sku,
            "name": row.get("name") or item.sku,
            "price": float(price),
            "qty": item.qty,
        })
    return out


def _total(lines: list[dict]) -> float:
    return round(sum(l["price"] * l["qty"] for l in lines), 2)


@public_router.post("/public/orders", status_code=201)
async def create_order(body: OrderIn, request: Request):
    store, suspended = await db.load_store_by_token(body.token)
    if suspended:
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    try:
        lines = build_lines(store.catalog_by_sku, body.items)
    except ValueError as e:
        raise HTTPException(422, str(e))
    subtotal = _total(lines)
    coupon, discount = None, 0.0
    if body.coupon:
        coupon = await coupons_routes.buscar(store.id, body.coupon)
        try:
            discount = coupons_routes.descuento(coupon, lines, coupons_routes.hoy(store.timezone))
        except ValueError as e:
            # 409 y no 422: chat.html distingue "el cupón ya no aplica" (lo quita y
            # avisa) de un carrito inválido.
            raise HTTPException(409, str(e))
    total = round(subtotal - discount, 2)
    order_id, session, pay_url = None, None, None
    if body.pago == "link":
        # El link va ANTES que la orden: si NetPay falla no se gasta folio ni cupón.
        order_id = str(uuid.uuid4())
        chat = _origen_del_chat(request.headers.get("origin"))
        session, pay_url = await _crear_link(store, chat, body.token, order_id, total)
    try:
        row = await db.create_order(
            store.id, body.session_id, lines, total, coupon, discount,
            order_id=order_id, payment=body.pago, netpay_session_id=session,
        )
    except LookupError as e:
        raise HTTPException(409, str(e))
    return {"id": str(row["id"]), "number": row["number"], "total": float(row["total"]),
            "discount": float(row["discount"]), "pay_url": pay_url}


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
        "SELECT t.netpay_secret FROM stores s JOIN tenants t ON t.id = s.tenant_id WHERE s.id = %s",
        (store.id,),
    )
    if not row or row["netpay_secret"] is None:
        raise HTTPException(409, "Esta tienda no tiene pago con tarjeta")
    # NetPay regresa al cliente al chat; chat.html lee ?orden= y muestra el ticket.
    regreso = f"{chat}/{token}?orden={order_id}"
    try:
        return await netpay.crear_link(netpay.descifrar(row["netpay_secret"]), order_id, total, store.name, regreso)
    except (netpay.NetPayError, RuntimeError) as e:
        log.warning("netpay crear_link tienda=%s: %s", store.id, e)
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
        "SELECT number, total, discount, coupon_code, lines, payment, paid_at IS NOT NULL AS paid"
        "  FROM orders WHERE id = %s AND store_id = %s",
        (_uuid(order_id), store.id),
    )
    if row is None:
        raise HTTPException(404, "orden no encontrada")
    # lines/discount: el chat arma el ticket aunque NetPay lo regrese a una pestaña nueva
    # (el carrito vivía en memoria de la otra).
    return {**row, "total": float(row["total"]), "discount": float(row["discount"])}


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
    await db.insert_event(store.id, body.session_id, "add_to_cart", skus=[body.sku])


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
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT taken_by, count(*) AS taken,"
        "       count(*) FILTER (WHERE status = 'completed') AS completed"
        "  FROM orders o JOIN stores s ON s.id = o.store_id"
        " WHERE s.tenant_id = %s AND taken_by IS NOT NULL"
        " GROUP BY taken_by ORDER BY taken DESC",
        (tid,),
    )


@router.get("")
async def list_orders(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    # Órdenes activas + completadas del último día — el tablero no necesita
    # arrastrar el historial completo (eso es cosa de /stats).
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT o.id, o.number, o.lines, o.total, o.coupon_code, o.discount, o.status, o.taken_by, o.taken_at,"
        "       o.completed_at, o.created_at, o.payment, o.paid_at, s.name AS store_name"
        "  FROM orders o JOIN stores s ON s.id = o.store_id"
        " WHERE s.tenant_id = %s"
        "   AND NOT (o.payment = 'link' AND o.paid_at IS NULL)"  # link sin pagar: aún no existe para el mostrador
        "   AND (o.status <> 'completed' OR o.completed_at >= now() - interval '1 day')"
        " ORDER BY o.created_at",
        (tid,),
    )


@router.post("/{order_id}/take")
async def take_order(
    order_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    # El WHERE status='pending' en el UPDATE es lo que evita la carrera entre dos
    # empleados dándole "tomar" al mismo tiempo — el mismo argumento de
    # db.create_quote sobre por qué el chequeo va DENTRO del UPDATE.
    tid = await _tenant_id(user, tenant_id)
    row = await db.query_one(
        "UPDATE orders o SET status = 'taken', taken_by = %s, taken_at = now()"
        " FROM stores s WHERE o.id = %s AND o.store_id = s.id AND s.tenant_id = %s"
        "   AND o.status = 'pending'"
        " RETURNING o.id, o.number, o.status, o.taken_by",
        (user["email"], order_id, tid),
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


@router.post("/{order_id}/complete")
async def complete_order(
    order_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    # Un user solo completa lo que él tomó; un admin/superadmin completa
    # cualquiera (mismo criterio de "el admin también puede tomar/completar").
    tid = await _tenant_id(user, tenant_id)
    is_admin = user["role"] in ("admin", "superadmin")
    row = await db.query_one(
        "UPDATE orders o SET status = 'completed', completed_at = now()"
        " FROM stores s WHERE o.id = %s AND o.store_id = s.id AND s.tenant_id = %s"
        "   AND o.status = 'taken' AND (o.taken_by = %s OR %s)"
        " RETURNING o.id, o.number, o.status",
        (order_id, tid, user["email"], is_admin),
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

    print("orders_routes offline OK")
