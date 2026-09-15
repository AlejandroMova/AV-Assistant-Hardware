"""Assets finales por sucursal (QR compuesto + cartel) — mismo cierre de M4 en
PLAN-DASHBOARD.md: el superadmin baja el QR/logo/colores de /superadmin/qr, se los
pasa a Claude Design, y el cartel resultante vuelve aquí. El admin de esa tienda
solo lo ve y lo descarga para imprimir — nunca sube.

GET vive en catalog_routes.list_stores (mismo query que ya usan /admin/catalogo y
/admin/marca, solo con 3 columnas más). Este módulo es nada más el POST, porque
su permiso (superadmin únicamente) es distinto al resto de /api/stores.
"""
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

import auth
import db

router = APIRouter(prefix="/api/stores")

MAX_ASSET_BYTES = 10 * 1024 * 1024  # un cartel a 300dpi tamaño carta cabe holgado
ASSET_COLUMN = {"qr": "qr_asset_url", "poster": "poster_asset_url"}
EXT_BY_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
    "application/pdf": "pdf",
}
BLOB_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()


@router.post("/{sid}/assets/{kind}")
async def upload_asset(
    sid: str,
    kind: str,
    request: Request,
    user: dict = Depends(auth.require_superadmin),
):
    """Body = el archivo crudo (mismo patrón que /api/branding/logo), sin multipart."""
    column = ASSET_COLUMN.get(kind)
    if column is None:
        raise HTTPException(404, f"kind inválido: {kind} (usa 'qr' o 'poster')")
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    ext = EXT_BY_TYPE.get(content_type)
    if ext is None:
        raise HTTPException(400, f"tipo de archivo no soportado: {content_type or '(vacío)'}")
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_ASSET_BYTES:
        raise HTTPException(413, "el archivo pasa de 10MB")
    if not BLOB_TOKEN:
        raise HTTPException(500, "BLOB_READ_WRITE_TOKEN no configurado en el backend")

    # Mismo PUT directo a la API REST de Vercel Blob que branding_routes.upload_logo.
    # Ruta fija por tienda+kind: resubir pisa la misma URL en vez de acumular huérfanos.
    path = f"assets/{sid}-{kind}.{ext}"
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
        f"UPDATE stores SET {column} = %s, assets_updated_at = now() WHERE id = %s"
        " RETURNING id, qr_asset_url, poster_asset_url, assets_updated_at",
        (url, sid),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    return row


if __name__ == "__main__":
    # Self-check offline (sin DB, sin red): forma de las tablas de validación.
    assert ASSET_COLUMN == {"qr": "qr_asset_url", "poster": "poster_asset_url"}
    assert EXT_BY_TYPE["application/pdf"] == "pdf"
    assert EXT_BY_TYPE["image/svg+xml"] == "svg"
    print("assets_routes offline OK")
