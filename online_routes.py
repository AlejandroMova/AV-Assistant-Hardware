"""Configuración del asistente en línea (M14 de PLAN-DASHBOARD.md). Nivel: admin del tenant
(y superadmin con ?tenant_id=), solo si el superadmin le prendió el en línea.

La fila es la `kind='online'` de `stores` (la crea admin_routes.set_online). Aquí se edita lo
que el cliente ve y el asistente sabe: de dónde sale el catálogo, dónde se recoge, si hay
envío y cuánto cuesta, los tiempos de entrega, contacto, horario, aviso de privacidad y el texto
de bienvenida del chat (los colores, el logo y el slogan son del tenant: branding_routes). El
nombre, la descripción y la zona horaria van por el mismo PUT. Como el resto, tarda hasta
60 s en llegar al chat (caché de load_store_by_token).
"""
from decimal import Decimal
from typing import Literal
from zoneinfo import available_timezones

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

import auth
import db
import orders_routes

router = APIRouter(prefix="/api/online", dependencies=[Depends(auth.require_admin)])

CAMPOS = (
    "name", "description", "timezone", "catalog_mode", "catalog_store_id", "pickup_mode", "pickup_store_id",
    "pickup_days_min", "pickup_days_max", "shipping_enabled", "shipping_cost", "free_shipping_from",
    "shipping_days_min", "shipping_days_max", "shipping_coverage", "contact_phone", "hours", "privacy_url",
    "welcome_subtitle", "language",
)


class OnlineSettingsIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=2000)  # entra al prompt, mismo tope que el perfil
    timezone: str
    catalog_mode: Literal["propio", "sucursal", "todas"]
    catalog_store_id: str | None = None
    pickup_mode: Literal["elige", "fija"]
    pickup_store_id: str | None = None
    pickup_days_min: int = Field(ge=0, le=60)
    pickup_days_max: int = Field(ge=0, le=60)
    shipping_enabled: bool
    shipping_cost: Decimal = Field(ge=0, le=100_000)
    free_shipping_from: Decimal | None = Field(None, gt=0, le=10_000_000)
    shipping_days_min: int = Field(ge=0, le=90)
    shipping_days_max: int = Field(ge=0, le=90)
    shipping_coverage: str | None = Field(None, max_length=300)
    contact_phone: str | None = Field(None, max_length=40)
    hours: str | None = Field(None, max_length=300)
    privacy_url: str | None = Field(None, max_length=500, pattern=r"^(https?://\S+)?$")
    # Texto junto a Polito en la bienvenida del chat en línea; vacío = el de siempre de chat.html.
    welcome_subtitle: str | None = Field(None, max_length=200)
    # Idioma del asistente. Vacío = no se toca (lo que ya tiene, aunque sea un valor viejo).
    language: Literal["Spanish (México)", "English (United States)"] | None = None

    @model_validator(mode="after")
    def _coherente(self):
        if self.pickup_days_min > self.pickup_days_max or self.shipping_days_min > self.shipping_days_max:
            raise ValueError("el mínimo de días no puede ser mayor que el máximo")
        if self.catalog_mode == "sucursal" and not self.catalog_store_id:
            raise ValueError("elige de qué sucursal sale el catálogo")
        if self.pickup_mode == "fija" and not self.pickup_store_id:
            raise ValueError("elige en qué sucursal se recoge")
        return self


async def _online(user: dict, tenant_id: str | None) -> dict:
    tid = await orders_routes._tenant_id(user, tenant_id)
    row = await db.query_one(
        "SELECT s.*, t.online_enabled, t.online_conv_limit, t.slug,"
        "       (s.payment_link AND t.netpay_secret IS NOT NULL) OR t.sin_precios AS pay_link"  # sin precios, el envío no pide tarjeta
        "  FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.tenant_id = %s AND s.kind = 'online'",
        (tid,),
    )
    if row is None or not row["online_enabled"]:
        raise HTTPException(403, "El asistente en línea no está activo para esta cuenta")
    return row


@router.get("/settings")
async def get_settings(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    row = await _online(user, tenant_id)
    sucursales = await db.query(
        "SELECT id, name FROM stores WHERE tenant_id = %s AND kind = 'tienda' ORDER BY created_at",
        (row["tenant_id"],),
    )
    conv = await db.online_conversations(row["id"])
    return {
        **{k: row[k] for k in CAMPOS},
        "id": row["id"], "slug": row["slug"], "pay_link": row["pay_link"],
        "conv_limit": row["online_conv_limit"], "conversaciones": conv, "sucursales": sucursales,
    }


@router.put("/settings")
async def put_settings(
    body: OnlineSettingsIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    row = await _online(user, tenant_id)
    if body.timezone not in available_timezones():
        raise HTTPException(400, "zona horaria no válida")
    # Las sucursales elegidas tienen que ser de este tenant (y no el mismo en línea).
    elegidas = {i for i in (body.catalog_store_id, body.pickup_store_id) if i}
    if elegidas:
        ok = await db.query(
            "SELECT id::text FROM stores WHERE tenant_id = %s AND kind = 'tienda' AND id = ANY(%s::uuid[])",
            (row["tenant_id"], list(elegidas)),
        )
        if len(ok) != len(elegidas):
            raise HTTPException(400, "esa sucursal no es de tu cuenta")
    valores = body.model_dump()
    for k in ("description", "shipping_coverage", "contact_phone", "hours", "privacy_url", "welcome_subtitle"):
        valores[k] = (valores[k] or "").strip() or None
    campos = [k for k in CAMPOS if k != "language" or valores[k]]
    sets = ", ".join(f"{k} = %s" for k in campos)
    return await db.query_one(
        f"UPDATE stores SET {sets} WHERE id = %s RETURNING id",
        (*[valores[k] for k in campos], row["id"]),
    )


if __name__ == "__main__":
    import pydantic

    base = dict(name="X en línea", timezone="America/Chihuahua", catalog_mode="propio", pickup_mode="elige",
                pickup_days_min=0, pickup_days_max=1, shipping_enabled=True, shipping_cost=99,
                shipping_days_min=2, shipping_days_max=5)
    OnlineSettingsIn(**base)
    for malo in ({"pickup_days_min": 3}, {"shipping_days_max": 1}, {"catalog_mode": "sucursal"},
                 {"pickup_mode": "fija"}, {"privacy_url": "javascript:alert(1)"}, {"shipping_cost": -1}):
        try:
            OnlineSettingsIn(**{**base, **malo})
            raise SystemExit(f"OnlineSettingsIn aceptó {malo}")
        except pydantic.ValidationError:
            pass
    assert set(OnlineSettingsIn.model_fields) == set(CAMPOS)
    print("online_routes offline OK")
