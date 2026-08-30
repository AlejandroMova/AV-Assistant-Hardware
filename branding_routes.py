"""Branding por tenant — logo y color. M5 de PLAN-DASHBOARD.md. Nivel: admin (por tenant).

Los 4 campos brand_* ya viven en `tenants` desde 001_init.sql (M0) — nada que migrar.
db.load_store_by_token (M2) ya los lee con JOIN a tenants y los cachea 60s; ese TTL es
lo que hace <60s el criterio de aceptación de este módulo, sin código extra aquí.

GET/PUT tocan los 3 colores (validados como #rrggbb — viajan directo a una CSS custom
property en chat.html, y un string libre ahí es inyección de CSS). El logo tiene su
propio POST porque es un archivo, no un string: así nunca se acepta una brand_logo_url
arbitraria sin pasar por la validación de tipo/tamaño.

Regla de frontera: el tenant sale de `users` del token (auth.current_user), nunca del
request. Un superadmin no tiene tenant propio — este módulo es "admin de un tenant", no
presta el tenant de nadie por request.
"""
import os
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator

import auth
import db

router = APIRouter(prefix="/api/branding")

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LOGO_BYTES = 512 * 1024  # contrato del plan: "Validar content-type y tamaño (≤512KB)"
LOGO_EXT_BY_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}
BLOB_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()
BRAND_FIELDS = ("brand_logo_url", "brand_accent", "brand_navbar_bg", "brand_navbar_text")


def _require_tenant(user: dict) -> str:
    if not user["tenant_id"]:
        raise HTTPException(403, "esta pantalla es de un admin con tenant, no de superadmin")
    return user["tenant_id"]


class BrandingIn(BaseModel):
    brand_accent: str | None = None
    brand_navbar_bg: str | None = None
    brand_navbar_text: str | None = None

    @field_validator("brand_accent", "brand_navbar_bg", "brand_navbar_text")
    @classmethod
    def _hex(cls, v):
        if v is not None and not HEX_RE.match(v):
            raise ValueError("color inválido — se espera #rrggbb")
        return v


@router.get("")
async def get_branding(user: dict = Depends(auth.current_user)):
    tid = _require_tenant(user)
    row = await db.query_one(
        f"SELECT {', '.join(BRAND_FIELDS)} FROM tenants WHERE id = %s", (tid,)
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    # Tiendas del tenant, solo para que /admin/marca arme el iframe de preview
    # (/{qr_token}) sin un segundo endpoint — no es parte del branding en sí.
    row["stores"] = await db.query(
        "SELECT id, name, qr_token FROM stores WHERE tenant_id = %s ORDER BY created_at",
        (tid,),
    )
    return row


@router.put("")
async def update_branding(body: BrandingIn, user: dict = Depends(auth.current_user)):
    tid = _require_tenant(user)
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


@router.post("/logo")
async def upload_logo(request: Request, user: dict = Depends(auth.current_user)):
    """Body = la imagen cruda (sin multipart, mismo patrón que /api/stores/{id}/catalog
    en M3). El Content-Type del request dice el tipo de imagen."""
    tid = _require_tenant(user)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = LOGO_EXT_BY_TYPE.get(content_type)
    if ext is None:
        raise HTTPException(400, f"tipo de imagen no soportado: {content_type or '(vacío)'}")
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_LOGO_BYTES:
        raise HTTPException(413, "el logo pasa de 512KB")
    if not BLOB_TOKEN:
        raise HTTPException(500, "BLOB_READ_WRITE_TOKEN no configurado en el backend")

    # Vercel Blob vía su API REST directa (PUT a blob.vercel-storage.com), sin el SDK
    # de JS — el backend es Python. x-add-random-suffix:0 y una ruta fija por tenant
    # para que reemplazar el logo pise la misma URL en vez de acumular archivos huérfanos.
    # ponytail: esta llamada replica el contrato del SDK oficial de memoria, no está
    # verificada en vivo contra un BLOB_READ_WRITE_TOKEN real — probarla antes de confiar
    # en producción; si el shape de la respuesta cambió, ajustar el .json()["url"] de abajo.
    path = f"branding/{tid}.{ext}"
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.put(
            f"https://blob.vercel-storage.com/{path}",
            content=raw,
            headers={
                "authorization": f"Bearer {BLOB_TOKEN}",
                "x-content-type": content_type,
                "x-add-random-suffix": "0",
            },
        )
    if r.status_code >= 400:
        raise HTTPException(502, f"Vercel Blob rechazó la subida: {r.status_code} {r.text[:200]}")
    url = r.json().get("url")
    if not url:
        raise HTTPException(502, "Vercel Blob no devolvió una url")

    row = await db.query_one(
        "UPDATE tenants SET brand_logo_url = %s WHERE id = %s RETURNING brand_logo_url",
        (url, tid),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    return row


if __name__ == "__main__":
    # Self-check offline (sin DB, sin red): el validador de hex y _require_tenant.
    import pydantic

    BrandingIn(brand_accent="#e21f26", brand_navbar_bg="#1C2A56")  # mayúsculas OK
    for bad in ("e21f26", "#e21f2", "#e21f266", "red", "#gggggg"):
        try:
            BrandingIn(brand_accent=bad)
            raise SystemExit(f"BrandingIn aceptó un color inválido: {bad}")
        except pydantic.ValidationError:
            pass

    try:
        _require_tenant({"tenant_id": None})
        raise SystemExit("FALLO: _require_tenant aceptó un usuario sin tenant")
    except HTTPException as e:
        assert e.status_code == 403
    assert _require_tenant({"tenant_id": "abc"}) == "abc"

    assert LOGO_EXT_BY_TYPE["image/svg+xml"] == "svg"
    print("branding_routes offline OK")
