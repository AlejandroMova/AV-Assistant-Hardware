"""Catálogo por tienda — subir CSV + estado. M3 de PLAN-DASHBOARD.md. Nivel: admin.

El CSV nunca se guarda: agent.parse_catalog() lo vuelve filas y se tira. Lo que
queda en `catalog_items` son los productos. Subir de nuevo = DELETE + INSERT en
una transacción (db.replace_catalog).

Ruteo: /api/stores/{id}/... — el id se valida contra el tenant del usuario
(_owned_store). Un admin solo toca sus tiendas; un superadmin, cualquiera.
`catalog_source` es solo una etiqueta ('csv' | 'api') — no guarda el archivo.
"""
import io

from fastapi import APIRouter, Depends, HTTPException, Query, Request

import agent
import auth
import db

router = APIRouter(prefix="/api/stores")

MAX_CSV_BYTES = 10 * 1024 * 1024  # ponytail: un catálogo de ferretería no llega a 10MB
SAMPLE_COLS = ("sku", "name", "category", "brand", "price", "stock")


async def _owned_store(store_id: str, user: dict) -> dict:
    row = await db.query_one(
        "SELECT s.*, t.name AS tenant_name FROM stores s"
        " JOIN tenants t ON t.id = s.tenant_id WHERE s.id = %s",
        (store_id,),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    if user["role"] != "superadmin" and str(row["tenant_id"]) != user["tenant_id"]:
        raise HTTPException(403, "esa tienda no es de tu tenant")
    return row


def _decode_csv(raw: bytes) -> str:
    # Excel / POS en México exportan con BOM o en cp1252 casi tan seguido como UTF-8.
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise HTTPException(400, "no se pudo leer el archivo como texto (¿es un CSV?)")


def _normalize(parsed):
    """Filas de parse_catalog -> listas para INSERT. Devuelve (rows, errors, warnings).
    errors != [] => 400 y no se toca la DB. warnings entran igual y se muestran."""
    errors, warnings = [], []

    rows = [r for r in parsed if any(v not in (None, "") for v in r.values())]
    if not rows:
        return [], ["el CSV no tiene filas de datos"], warnings
    if all(r["sku"] in (None, "") for r in rows):
        return [], ["no se encontró una columna de SKU / Código — nada que identificar"], warnings

    sin_sku = sum(r["sku"] in (None, "") for r in rows)
    if sin_sku:
        errors.append(f"{sin_sku} fila(s) sin SKU")

    # precio/stock que no castearon -> NULL + aviso: insertar el string crudo rompe
    # la columna numeric y aborta la transacción entera.
    for campo in ("price", "stock"):
        malos = sum(
            not isinstance(r[campo], (int, float)) and r[campo] not in (None, "")
            for r in rows
        )
        if malos:
            warnings.append(f"{malos} fila(s) con {campo} no numérico — quedaron vacías")
        for r in rows:
            if not isinstance(r[campo], (int, float)):
                r[campo] = None

    # PK (store_id, sku): dedup last-wins dentro del mismo CSV.
    por_sku = {r["sku"]: r for r in rows if r["sku"] not in (None, "")}
    dups = len(rows) - sin_sku - len(por_sku)
    if dups:
        warnings.append(f"{dups} SKU duplicado(s) en el CSV — se usó la última fila de cada uno")
    return list(por_sku.values()), errors, warnings


@router.get("")
async def list_stores(user: dict = Depends(auth.current_user)):
    """Las tiendas que el usuario puede administrar. Alimenta /admin/catalogo."""
    where, params = "", ()
    if user["role"] != "superadmin":
        if not user["tenant_id"]:
            return []
        where, params = " WHERE s.tenant_id = %s", (user["tenant_id"],)
    return await db.query(
        "SELECT s.id, s.name, s.location, t.name AS tenant, s.catalog_source,"
        "       s.catalog_updated_at,"
        "       (SELECT count(*) FROM catalog_items c WHERE c.store_id = s.id) AS item_count"
        "  FROM stores s JOIN tenants t ON t.id = s.tenant_id" + where +
        " ORDER BY t.name, s.created_at",
        params,
    )


@router.get("/{store_id}/catalog/status")
async def catalog_status(store_id: str, user: dict = Depends(auth.current_user)):
    store = await _owned_store(store_id, user)
    sample = await db.query(
        f"SELECT {', '.join(SAMPLE_COLS)} FROM catalog_items"
        " WHERE store_id = %s ORDER BY sku LIMIT 5",
        (store_id,),
    )
    count = await db.query_one(
        "SELECT count(*) AS n FROM catalog_items WHERE store_id = %s", (store_id,)
    )
    return {
        "items": count["n"],
        "updated_at": store["catalog_updated_at"],
        "source": store["catalog_source"],
        "warnings": store["catalog_warnings"],
        "sample": sample,
    }


@router.post("/{store_id}/catalog")
async def upload_catalog(
    store_id: str,
    request: Request,
    dry_run: bool = Query(False),
    user: dict = Depends(auth.current_user),
):
    """Body = el CSV crudo (text/csv). ponytail: sin multipart — un solo archivo y
    ningún otro campo, así python-multipart no entra como dependencia.
    dry_run=true: parsea y devuelve preview + warnings SIN tocar la DB (la pantalla
    lo usa para el preview antes de confirmar)."""
    await _owned_store(store_id, user)
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "el CSV pasa de 10 MB")

    parsed, parse_warnings = agent.parse_catalog(io.StringIO(_decode_csv(raw)))
    rows, errors, norm_warnings = _normalize(parsed)
    warnings = parse_warnings + norm_warnings

    if errors:
        # 400 con los warnings incluidos y sin tocar la DB (contrato de M3).
        raise HTTPException(400, {"errors": errors, "warnings": warnings})

    sample = [{k: r[k] for k in SAMPLE_COLS} for r in rows[:5]]
    if dry_run:
        return {"dry_run": True, "item_count": len(rows), "warnings": warnings, "sample": sample}

    await db.replace_catalog(store_id, rows, warnings)
    return {"item_count": len(rows), "warnings": warnings, "sample": sample}


if __name__ == "__main__":
    # Self-check offline (sin DB): parseo + normalización de CSVs en español.
    def norm(csv_text):
        return _normalize(agent.parse_catalog(io.StringIO(csv_text))[0])

    # fila sin SKU -> error; el resto se normaliza igual
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\n"
        "PT-1,Pintura,Pintura,Comex,$28.50,34\n,Sin sku,x,y,1,1\n"
    )
    assert errors and "sin SKU" in errors[0], errors

    # dedup last-wins + casteo de precio con símbolo
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\n"
        "PT-1,Pintura,Pintura,Comex,$28.50,34\nPT-1,Pintura v2,Pintura,Comex,29,10\n"
    )
    assert not errors and len(rows) == 1 and rows[0]["price"] == 29.0, (errors, rows)
    assert any("duplicado" in w for w in warns), warns

    # precio no numérico -> NULL + warning, no rompe
    rows, errors, warns = norm(
        "Código,Nombre,Categoría,Marca,Precio,Existencia\nA-1,Cosa,C,M,N/A,5\n"
    )
    assert not errors and rows[0]["price"] is None, (errors, rows)
    assert any("no numérico" in w for w in warns), warns

    # headers desconocidos -> error, cero filas, la DB no se toca
    rows, errors, warns = norm("foo,bar,baz\n1,2,3\n")
    assert errors and not rows, (errors, rows)

    print("catalog_routes offline OK")
