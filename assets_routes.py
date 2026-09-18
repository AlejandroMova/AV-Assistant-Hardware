"""Assets finales por sucursal (QR compuesto + cartel) — mismo cierre de M4 en
PLAN-DASHBOARD.md: el superadmin baja el QR/logo/colores de /superadmin/qr, se los
pasa a Claude Design, y el/los cartel(es) resultantes vuelven aquí. El admin de esa
tienda solo los ve y los descarga para imprimir — nunca sube.

El cartel default ya no depende solo de ese paso manual: poster_gen.py sube por
este mismo camino (put_blob + insert_asset, abajo) cada vez que cambia la marca.
El flujo manual sigue vivo para tamaños/idiomas especiales.

Varios assets por tienda A PROPÓSITO: `store_assets` es 1-a-muchos (tabloide y
carta, español e inglés, entrada y pasillo, etc.), no una columna en `stores` que
solo aguantara uno. Subir NUNCA pisa uno existente — agrega una fila; borrar es un
DELETE explícito. `label` es texto libre del superadmin para distinguirlos en la
lista, opcional.

GET vive en catalog_routes.list_stores (mismo query que ya usan /admin/catalogo y
/admin/marca, con un `json_agg` de más). Este módulo es el POST/DELETE, porque su
permiso (superadmin únicamente) es distinto al resto de /api/stores.
"""
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

import auth
import db

router = APIRouter(prefix="/api/stores")

MAX_ASSET_BYTES = 10 * 1024 * 1024  # un cartel a 300dpi tamaño carta cabe holgado
ASSET_KINDS = {"qr", "poster"}
EXT_BY_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/svg+xml": "svg",
    "application/pdf": "pdf",
}
BLOB_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()


async def put_blob(path: str, raw: bytes, content_type: str) -> str:
    """PUT directo a la API REST de Vercel Blob, CON sufijo random: a diferencia
    del logo de branding_routes (1 por tenant, se reemplaza), aquí puede haber
    varios del mismo kind/path — cada uno necesita su propia URL. Compartido con
    poster_gen.regenerate_posters_for_tenant, que sube por el mismo camino."""
    if not BLOB_TOKEN:
        raise HTTPException(500, "BLOB_READ_WRITE_TOKEN no configurado en el backend")
    async with httpx.AsyncClient(timeout=15.0) as c:
        r = await c.put(
            f"https://blob.vercel-storage.com/{path}",
            content=raw,
            headers={
                "authorization": f"Bearer {BLOB_TOKEN}",
                "x-content-type": content_type,
                "x-add-random-suffix": "1",
            },
        )
    if r.status_code >= 400:
        raise HTTPException(502, f"Vercel Blob rechazó la subida: {r.status_code} {r.text[:200]}")
    url = r.json().get("url")
    if not url:
        raise HTTPException(502, "Vercel Blob no devolvió una url")
    return url


async def insert_asset(store_id: str, kind: str, label: str | None, url: str) -> dict:
    return await db.query_one(
        "INSERT INTO store_assets (store_id, kind, label, url) VALUES (%s, %s, %s, %s)"
        " RETURNING id, kind, label, url, created_at",
        (store_id, kind, label, url),
    )


@router.post("/{sid}/assets/{kind}", status_code=201)
async def upload_asset(
    sid: str,
    kind: str,
    request: Request,
    label: str | None = Query(None, max_length=100),
    user: dict = Depends(auth.require_superadmin),
):
    """Body = el archivo crudo (mismo patrón que /api/branding/logo), sin multipart.
    Siempre INSERTa una fila nueva — nunca reemplaza una existente (ver docstring
    del módulo)."""
    if kind not in ASSET_KINDS:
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
    store = await db.query_one("SELECT id FROM stores WHERE id = %s", (sid,))
    if store is None:
        raise HTTPException(404, "tienda no encontrada")

    url = await put_blob(f"assets/{sid}-{kind}.{ext}", raw, content_type)
    return await insert_asset(sid, kind, label, url)


@router.delete("/{sid}/assets/{asset_id}", status_code=204)
async def delete_asset(sid: str, asset_id: str, user: dict = Depends(auth.require_superadmin)):
    """No borra el blob en Vercel Storage, solo la fila — un huérfano ahí es
    barato y no vale la pena la llamada extra a la API de Blob para esto."""
    row = await db.query_one(
        "DELETE FROM store_assets WHERE id = %s AND store_id = %s RETURNING id",
        (asset_id, sid),
    )
    if row is None:
        raise HTTPException(404, "asset no encontrado")


if __name__ == "__main__":
    # Self-check offline (sin DB, sin red).
    assert ASSET_KINDS == {"qr", "poster"}
    assert EXT_BY_TYPE["application/pdf"] == "pdf"
    assert EXT_BY_TYPE["image/svg+xml"] == "svg"
    print("assets_routes offline OK")
