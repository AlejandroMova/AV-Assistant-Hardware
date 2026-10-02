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
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import auth
import coupons_routes
import db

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
async def create_order(body: OrderIn):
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
            discount = coupons_routes.descuento(coupon, subtotal, coupons_routes.hoy())
        except ValueError as e:
            # 409 y no 422: chat.html distingue "el cupón ya no aplica" (lo quita y
            # avisa) de un carrito inválido.
            raise HTTPException(409, str(e))
    try:
        row = await db.create_order(
            store.id, body.session_id, lines, round(subtotal - discount, 2), coupon, discount
        )
    except LookupError as e:
        raise HTTPException(409, str(e))
    return {"number": row["number"], "total": float(row["total"]), "discount": float(row["discount"])}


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
        "       o.completed_at, o.created_at, s.name AS store_name"
        "  FROM orders o JOIN stores s ON s.id = o.store_id"
        " WHERE s.tenant_id = %s"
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
