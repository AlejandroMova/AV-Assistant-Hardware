"""Cupones de descuento por tienda.

Dos routers, mismo reparto que orders_routes.py:
- `router` (prefix `/api/coupons`): el ADMIN del tenant crea, lista, activa/desactiva
  y borra los cupones de sus tiendas (/admin/cupones).
- `public_router`: `POST /public/coupons/check` — el CLIENTE desde chat.html revisa
  que el código exista antes de verlo en el carrito, autenticado por `token` de
  tienda. No cuenta un uso: el uso se cuenta solo al crear la orden
  (orders_routes.create_order → db.create_order).

El descuento lo decide `descuento()` en el servidor al crear la orden; chat.html
hace la misma cuenta solo para mostrarla.
"""
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import auth
import db

log = logging.getLogger("altavision.coupons")

router = APIRouter(prefix="/api/coupons", dependencies=[Depends(auth.require_admin)])
public_router = APIRouter()

# ponytail: una sola zona para el vencimiento ("vale hasta ese día"); las tiendas no
# guardan su zona. Si entra una tienda de US, agregar `timezone` a stores y usarla aquí.
ZONA = ZoneInfo("America/Mexico_City")

_COLS = "id, store_id, code, description, kind, value, min_total, expires_at, max_uses, uses, active"


class CouponIn(BaseModel):
    store_id: str
    code: str = Field(min_length=1, max_length=40)
    description: str = Field("", max_length=300)
    kind: str = Field(pattern="^(fixed|percent)$")
    value: float = Field(gt=0)
    min_total: float | None = Field(None, gt=0)
    expires_at: date | None = None
    max_uses: int | None = Field(None, ge=1)


class CouponActiveIn(BaseModel):
    active: bool


class CouponCheckIn(BaseModel):
    token: str
    code: str = Field(min_length=1, max_length=40)


def hoy() -> date:
    return datetime.now(ZONA).date()


def descuento(coupon: dict | None, subtotal: float | None, dia: date) -> float:
    """Cuánto se descuenta de `subtotal`. ValueError con el motivo que ve el cliente
    si el cupón no aplica. `subtotal=None` revisa todo menos la compra mínima (el
    check del chat, cuando el carrito puede estar vacío todavía)."""
    if coupon is None or not coupon["active"]:
        raise ValueError("Cupón no válido")
    if coupon["expires_at"] is not None and coupon["expires_at"] < dia:
        raise ValueError("Este cupón ya venció")
    if coupon["max_uses"] is not None and coupon["uses"] >= coupon["max_uses"]:
        raise ValueError("Este cupón ya se agotó")
    if subtotal is None:
        return 0.0
    min_total = coupon["min_total"]
    if min_total is not None and subtotal < float(min_total):
        raise ValueError(f"Este cupón es para compras desde ${float(min_total):,.2f}")
    value = float(coupon["value"])
    if coupon["kind"] == "percent":
        return round(subtotal * value / 100, 2)
    return round(min(value, subtotal), 2)  # el total nunca baja de $0


async def buscar(store_id: str, code: str) -> dict | None:
    return await db.query_one(
        f"SELECT {_COLS} FROM coupons WHERE store_id = %s AND upper(code) = upper(%s)",
        (store_id, code.strip()),
    )


async def _tenant_id(user: dict, tenant_id: str | None) -> str:
    # Mismo patrón que team_routes._tenant_id / orders_routes._tenant_id.
    if user["role"] == "superadmin":
        if not tenant_id:
            raise HTTPException(400, "falta ?tenant_id=")
        return tenant_id
    if tenant_id and tenant_id != user["tenant_id"]:
        raise HTTPException(403, "ese tenant no es el tuyo")
    if not user["tenant_id"]:
        raise HTTPException(403, "usuario sin tenant")
    return user["tenant_id"]


@router.get("")
async def list_coupons(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT c.id, c.store_id, c.code, c.description, c.kind, c.value, c.min_total,"
        "       c.expires_at, c.max_uses, c.uses, c.active, c.created_at, s.name AS store_name"
        "  FROM coupons c JOIN stores s ON s.id = c.store_id"
        " WHERE s.tenant_id = %s ORDER BY c.created_at DESC",
        (tid,),
    )


@router.post("", status_code=201)
async def create_coupon(
    body: CouponIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    if body.kind == "percent" and body.value > 100:
        raise HTTPException(422, "un porcentaje no puede pasar de 100")
    store = await db.query_one(
        "SELECT 1 FROM stores WHERE id = %s AND tenant_id = %s", (body.store_id, tid)
    )
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    code = body.code.strip().upper()
    if not code:
        raise HTTPException(422, "falta el nombre del cupón")
    # El índice único (store_id, upper(code)) decide si ya existe — sin SELECT
    # previo que otro request pueda ganarle.
    row = await db.query_one(
        "INSERT INTO coupons (store_id, code, description, kind, value, min_total, expires_at, max_uses)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (store_id, upper(code)) DO NOTHING"
        f" RETURNING {_COLS}",
        (body.store_id, code, body.description.strip(), body.kind, body.value,
         body.min_total, body.expires_at, body.max_uses),
    )
    if row is None:
        raise HTTPException(409, f"ya existe el cupón {code} en esa tienda")
    return row


@router.put("/{coupon_id}")
async def set_active(
    coupon_id: str, body: CouponActiveIn,
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    tid = await _tenant_id(user, tenant_id)
    row = await db.query_one(
        "UPDATE coupons c SET active = %s FROM stores s"
        " WHERE c.id = %s AND c.store_id = s.id AND s.tenant_id = %s"
        " RETURNING c.id, c.active",
        (body.active, coupon_id, tid),
    )
    if row is None:
        raise HTTPException(404, "cupón no encontrado")
    return row


@router.delete("/{coupon_id}", status_code=204)
async def delete_coupon(
    coupon_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    # Las órdenes ya hechas guardan su coupon_code y discount: borrar el cupón no las mueve.
    tid = await _tenant_id(user, tenant_id)
    n = await db.execute(
        "DELETE FROM coupons c USING stores s"
        " WHERE c.id = %s AND c.store_id = s.id AND s.tenant_id = %s",
        (coupon_id, tid),
    )
    if not n:
        raise HTTPException(404, "cupón no encontrado")


@public_router.post("/public/coupons/check")
async def check_coupon(body: CouponCheckIn):
    store, suspended = await db.load_store_by_token(body.token)
    if suspended:
        raise HTTPException(403, "Servicio no disponible")
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    coupon = await buscar(store.id, body.code)
    try:
        descuento(coupon, None, hoy())
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {
        "code": coupon["code"],
        "kind": coupon["kind"],
        "value": float(coupon["value"]),
        "min_total": float(coupon["min_total"]) if coupon["min_total"] is not None else None,
    }


if __name__ == "__main__":
    # Self-check offline (sin DB) de la cuenta del descuento.
    import pydantic

    dia = date(2026, 10, 2)
    base = {"active": True, "expires_at": None, "max_uses": None, "uses": 0,
            "min_total": None, "kind": "percent", "value": 10}

    assert descuento(base, 580.0, dia) == 58.0
    assert descuento({**base, "kind": "fixed", "value": 100}, 580.0, dia) == 100.0
    assert descuento({**base, "kind": "fixed", "value": 100}, 60.0, dia) == 60.0  # no baja de $0
    assert descuento({**base, "value": 100}, 580.0, dia) == 580.0
    assert descuento({**base, "expires_at": dia}, 100.0, dia) == 10.0  # vale el último día
    assert descuento({**base, "min_total": 500}, 500.0, dia) == 50.0
    assert descuento({**base, "min_total": 500}, None, dia) == 0.0      # check sin carrito

    for bad, motivo in (
        (None, "no válido"),
        ({**base, "active": False}, "no válido"),
        ({**base, "expires_at": date(2026, 10, 1)}, "venció"),
        ({**base, "max_uses": 3, "uses": 3}, "agotó"),
        ({**base, "min_total": 500}, "desde $500.00"),
    ):
        try:
            descuento(bad, 499.0, dia)
            raise SystemExit(f"descuento aceptó un cupón que no aplica: {bad}")
        except ValueError as e:
            assert motivo in str(e), (motivo, str(e))

    for bad in ({"kind": "otro"}, {"value": 0}, {"code": ""}, {"max_uses": 0}, {"min_total": 0}):
        try:
            CouponIn(**{"store_id": "s", "code": "X", "kind": "fixed", "value": 10, **bad})
            raise SystemExit(f"CouponIn aceptó algo inválido: {bad}")
        except pydantic.ValidationError:
            pass

    print("coupons_routes offline OK")
