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
from pydantic import BaseModel, Field, model_validator

import auth
import db

log = logging.getLogger("altavision.coupons")

router = APIRouter(prefix="/api/coupons", dependencies=[Depends(auth.require_admin)])
public_router = APIRouter()

_COLS = "id, store_id, code, description, kind, value, min_total, expires_at, max_uses, uses, active, skus"

NO_APLICA = "Este cupón no es válido para estos productos"


class CouponTerms(BaseModel):
    """Los términos del descuento. Los comparten el cupón suelto (/admin/cupones) y el de una
    campaña (campaigns_routes), que los manda dentro de su propio formulario."""
    kind: str = Field(pattern="^(fixed|percent|per_unit)$")
    value: float = Field(gt=0)
    min_total: float | None = Field(None, gt=0)
    max_uses: int | None = Field(None, ge=1)
    skus: list[str] | None = Field(None, max_length=500)  # None = todos los productos

    @model_validator(mode="after")
    def _porcentaje(self):
        if self.kind == "percent" and self.value > 100:
            raise ValueError("un porcentaje no puede pasar de 100")
        return self


class CouponIn(CouponTerms):
    store_id: str
    code: str = Field(min_length=1, max_length=40)
    description: str = Field("", max_length=300)
    expires_at: date | None = None


class CouponActiveIn(BaseModel):
    active: bool


class CouponCheckIn(BaseModel):
    token: str
    code: str = Field(min_length=1, max_length=40)


def hoy(timezone: str) -> date:
    # El vencimiento ("vale hasta ese día") es en la hora de la tienda (stores.timezone).
    return datetime.now(ZoneInfo(timezone)).date()


def descuento(coupon: dict | None, lines: list[dict] | None, dia: date) -> float:
    """Cuánto se descuenta del carrito `lines` ({sku, price, qty}, de build_lines).
    ValueError con el motivo que ve el cliente si el cupón no aplica. `lines=None`
    revisa todo menos el carrito (el check del chat, cuando puede estar vacío).

    Con `skus`, solo cuentan las líneas de esos productos; la compra mínima se
    compara contra el carrito completo. chat.html (cartDiscount) hace esta misma
    cuenta para mostrarla."""
    if coupon is None or not coupon["active"]:
        raise ValueError("Cupón no válido")
    if coupon["expires_at"] is not None and coupon["expires_at"] < dia:
        raise ValueError("Este cupón ya venció")
    if coupon["max_uses"] is not None and coupon["uses"] >= coupon["max_uses"]:
        raise ValueError("Este cupón ya se agotó")
    if lines is None:
        return 0.0
    subtotal = sum(l["price"] * l["qty"] for l in lines)
    min_total = coupon["min_total"]
    if min_total is not None and subtotal < float(min_total):
        raise ValueError(f"Este cupón es para compras desde ${float(min_total):,.2f}")
    skus = coupon.get("skus")
    if skus is not None:
        lines = [l for l in lines if l["sku"] in skus]
        if not lines:
            raise ValueError(NO_APLICA)
    value = float(coupon["value"])
    if coupon["kind"] == "per_unit":
        return round(sum(min(value, l["price"]) * l["qty"] for l in lines), 2)  # una pieza no baja de $0
    base = sum(l["price"] * l["qty"] for l in lines)
    if coupon["kind"] == "percent":
        return round(base * value / 100, 2)
    return round(min(value, base), 2)  # el total nunca baja de $0


async def buscar(store_id: str, code: str) -> dict | None:
    return await db.query_one(
        f"SELECT {_COLS} FROM coupons WHERE store_id = %s AND upper(code) = upper(%s)",
        (store_id, code.strip()),
    )


async def validar_skus(store_id: str, skus: list[str] | None) -> list[str] | None:
    """Limpia la lista de SKUs del cupón y revisa que estén en el catálogo que ve el chat de
    esa tienda: el en línea con catálogo de una sucursal o de todas no tiene filas propias en
    catalog_items (db.catalog_ids_of). None = todos los productos."""
    if skus is None:
        return None
    skus = list(dict.fromkeys(s.strip() for s in skus if s.strip()))
    if not skus:
        raise HTTPException(422, "elige al menos un producto")
    found = await db.query(
        "SELECT DISTINCT sku FROM catalog_items WHERE store_id = ANY(%s) AND sku = ANY(%s)",
        (await db.catalog_ids_of(store_id), skus),
    )
    faltan = set(skus) - {r["sku"] for r in found}
    if faltan:
        raise HTTPException(
            422, "estos SKUs no están en el catálogo de la tienda: " + ", ".join(sorted(faltan))
        )
    return skus


def publico(coupon: dict) -> dict:
    """Lo que el chat necesita del cupón para mostrar el descuento (cartDiscount)."""
    return {
        "code": coupon["code"],
        "kind": coupon["kind"],
        "value": float(coupon["value"]),
        "min_total": float(coupon["min_total"]) if coupon["min_total"] is not None else None,
        "skus": coupon["skus"],
    }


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
        "       c.expires_at, c.max_uses, c.uses, c.active, c.skus, c.created_at, s.name AS store_name"
        "  FROM coupons c JOIN stores s ON s.id = c.store_id"
        " WHERE s.tenant_id = %s ORDER BY c.created_at DESC",
        (tid,),
    )


@router.post("", status_code=201)
async def create_coupon(
    body: CouponIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    store = await db.query_one(
        "SELECT 1 FROM stores WHERE id = %s AND tenant_id = %s", (body.store_id, tid)
    )
    if store is None:
        raise HTTPException(404, "tienda no encontrada")
    code = body.code.strip().upper()
    if not code:
        raise HTTPException(422, "falta el nombre del cupón")
    skus = await validar_skus(body.store_id, body.skus)
    # El índice único (store_id, upper(code)) decide si ya existe — sin SELECT
    # previo que otro request pueda ganarle.
    row = await db.query_one(
        "INSERT INTO coupons (store_id, code, description, kind, value, min_total, expires_at, max_uses, skus)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (store_id, upper(code)) DO NOTHING"
        f" RETURNING {_COLS}",
        (body.store_id, code, body.description.strip(), body.kind, body.value,
         body.min_total, body.expires_at, body.max_uses, skus),
    )
    if row is None:
        raise HTTPException(409, f"ya existe el cupón {code} en esa tienda")
    return row


@router.get("/products")
async def list_products(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    """Los productos de las tiendas del tenant, para el buscador de SKUs de /admin/cupones."""
    # ponytail: trae todo el catálogo de una vez y el navegador filtra. Si una tienda
    # llega a decenas de miles de productos, buscar en el servidor por tienda y prefijo.
    tid = await _tenant_id(user, tenant_id)
    filas = await db.query(
        "SELECT c.store_id, c.sku, c.name, c.price"
        "  FROM catalog_items c JOIN stores s ON s.id = c.store_id"
        " WHERE s.tenant_id = %s ORDER BY c.sku",
        (tid,),
    )
    # El en línea con catálogo prestado (de una sucursal o de todas) no tiene filas propias:
    # se le ponen las de las tiendas de donde sale su catálogo, como las ve el chat.
    online = await db.query_one(
        "SELECT id FROM stores WHERE tenant_id = %s AND kind = 'online' AND catalog_mode <> 'propio'", (tid,)
    )
    if online:
        filas += [{**p, "store_id": online["id"]} for p in await catalog_products(online["id"])]
    return filas


async def catalog_products(store_id) -> list[dict]:
    """Los productos que ve el chat de `store_id` (un SKU una vez), para los buscadores de SKUs."""
    return await db.query(
        "SELECT DISTINCT ON (sku) sku, name, price FROM catalog_items"
        " WHERE store_id = ANY(%s) ORDER BY sku",
        (await db.catalog_ids_of(store_id),),
    )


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
    if not store.orders:
        raise HTTPException(403, "Esta tienda no recibe pedidos por el chat")
    if store.sin_precios:
        raise HTTPException(403, "Esta tienda no maneja cupones en el chat")
    coupon = await buscar(store.id, body.code)
    try:
        descuento(coupon, None, hoy(store.timezone))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return publico(coupon)


if __name__ == "__main__":
    # Self-check offline (sin DB) de la cuenta del descuento.
    import pydantic

    def carrito(*pares):
        """carrito(("PT-1", 250.0, 2), ...) -> líneas como las de build_lines."""
        return [{"sku": s, "price": p, "qty": q} for s, p, q in pares]

    def un_renglon(total):
        return carrito(("X", total, 1))

    dia = date(2026, 10, 2)
    base = {"active": True, "expires_at": None, "max_uses": None, "uses": 0,
            "min_total": None, "kind": "percent", "value": 10, "skus": None}

    # Sin skus: igual que antes de los cupones por pieza.
    assert descuento(base, un_renglon(580.0), dia) == 58.0
    assert descuento({**base, "kind": "fixed", "value": 100}, un_renglon(580.0), dia) == 100.0
    assert descuento({**base, "kind": "fixed", "value": 100}, un_renglon(60.0), dia) == 60.0  # no baja de $0
    assert descuento({**base, "value": 100}, un_renglon(580.0), dia) == 580.0
    assert descuento({**base, "expires_at": dia}, un_renglon(100.0), dia) == 10.0  # vale el último día
    assert descuento({**base, "min_total": 500}, un_renglon(500.0), dia) == 50.0
    assert descuento({**base, "min_total": 500}, None, dia) == 0.0      # check sin carrito

    # Por pieza y con skus.
    cart = carrito(("PT-1", 250.0, 3), ("PT-2", 10.0, 1), ("BR-9", 100.0, 2))
    por_pieza = {**base, "kind": "per_unit", "value": 15}
    assert descuento(por_pieza, cart, dia) == 15 * 3 + 10 + 15 * 2      # PT-2 cuesta menos que el cupón
    assert descuento({**por_pieza, "skus": ["PT-1", "PT-2"]}, cart, dia) == 15 * 3 + 10
    assert descuento({**base, "skus": ["BR-9"]}, cart, dia) == 20.0     # 10% de 200
    assert descuento({**base, "kind": "fixed", "value": 500, "skus": ["BR-9"]}, cart, dia) == 200.0
    # La compra mínima es sobre todo el carrito (960), no solo lo de los skus.
    assert descuento({**por_pieza, "skus": ["BR-9"], "min_total": 900}, cart, dia) == 30.0
    assert descuento({**por_pieza, "skus": ["OTRO"]}, None, dia) == 0.0  # check sin carrito

    for bad, motivo in (
        (None, "no válido"),
        ({**base, "active": False}, "no válido"),
        ({**base, "expires_at": date(2026, 10, 1)}, "venció"),
        ({**base, "max_uses": 3, "uses": 3}, "agotó"),
        ({**base, "min_total": 500}, "desde $500.00"),
        ({**base, "kind": "per_unit", "skus": ["OTRO"]}, "no es válido para estos productos"),
    ):
        try:
            descuento(bad, un_renglon(499.0), dia)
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
