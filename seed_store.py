"""Siembra la tienda de prueba (M2): tenant "Ferretería Chiconcuac" + una
sucursal con el store_map real + su catálogo desde catalog.csv.

Sin subida de CSV todavía (eso es M3) — este script es el atajo para tener una
tienda contra la cual probar el chat multi-tenant. Idempotente: re-correrlo
reemplaza el catálogo de la sucursal, no duplica el tenant.

    ../venv/bin/python seed_store.py                # Chiconcuac desde catalog.csv
    ../venv/bin/python seed_store.py otra otro.csv  # una 2a tienda, otro catálogo

La 2a forma sirve para la aceptación de M2 ("dos stores con catálogos distintos
responden distinto en el mismo backend").
"""
import asyncio
import base64
import secrets
import sys

import psycopg

from agent import load_catalog
from catalog_routes import _check_and_clean_catalog_urls
from db import DATABASE_URL

STORE_MAP = """
Pasillo 1: Pintura y accesorios — pintura, rodillos, brochas, cinta de pintor, thinner
Pasillo 2: Plomería — tubería, llaves, conexiones, selladores para agua
Pasillo 3: Electricidad — cable, contactos, apagadores, extensiones, focos
Pasillo 4: Tornillería y fijaciones — tornillos, taquetes, anclajes, pernos, tuercas
Pasillo 5: Herramienta manual — martillos, desarmadores, llaves, cinta métrica, niveles
Pasillo 6: Herramienta eléctrica — taladros, sierras, lijadoras, cargadores y baterías
Pasillo 7: Jardín y exterior — mangueras, macetas, tierra, fertilizante, herramienta de jardín
Pasillo 8: Adhesivos y selladores — pegamentos, silicón, resinas epóxicas, cinta doble cara
Caja / Entrada — junto al Pasillo 1
""".strip()

CANONICAL = ["sku", "name", "description", "category", "brand", "price", "stock", "unit", "image", "manual_url"]


def _qr_token():
    return base64.b32encode(secrets.token_bytes(5)).decode().lower()


def seed(slug, name, store_name, csv_path):
    rows = load_catalog(csv_path)
    # Mismo chequeo que la subida real por la web (M3): un manual_url/image generado
    # por BRAND_URL_TEMPLATES que no carga se limpia antes de guardarse, no se queda
    # roto -- seed_store.py es el atajo local, no debe saltarse esa protección.
    for warning in asyncio.run(_check_and_clean_catalog_urls(rows)):
        print(f"seed_store warning: {warning} ({csv_path})")

    with psycopg.connect(DATABASE_URL, autocommit=False) as conn:
        tenant = conn.execute(
            "INSERT INTO tenants (name, slug) VALUES (%s, %s)"
            " ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name RETURNING id",
            (name, slug),
        ).fetchone()[0]

        store = conn.execute(
            "SELECT id FROM stores WHERE tenant_id = %s AND name = %s", (tenant, store_name)
        ).fetchone()
        if store is None:
            store_id = conn.execute(
                "INSERT INTO stores (tenant_id, name, location, store_map, qr_token)"
                " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (tenant, store_name, "Chiconcuac, Estado de México", STORE_MAP, _qr_token()),
            ).fetchone()[0]
        else:
            store_id = store[0]

        conn.execute("DELETE FROM catalog_items WHERE store_id = %s", (store_id,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO catalog_items (store_id, sku, name, description, category,"
                " brand, price, stock, unit, image, manual_url)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [(store_id, *[r[f] for f in CANONICAL]) for r in rows],
            )
        conn.execute(
            "UPDATE stores SET catalog_source = 'csv', catalog_updated_at = now() WHERE id = %s",
            (store_id,),
        )
        conn.commit()

        token = conn.execute(
            "SELECT qr_token FROM stores WHERE id = %s", (store_id,)
        ).fetchone()[0]
    print(f"{store_name}: {len(rows)} productos — token {token}")
    print(f"  probar: curl -N -XPOST localhost:8000/chat -H content-type:application/json \\")
    print(f"          -d '{{\"session_id\":\"s1\",\"message\":\"¿tienen pintura?\",\"token\":\"{token}\"}}'")


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        slug = sys.argv[1]
        seed(slug, slug.title(), f"Sucursal {slug.title()}", sys.argv[2])
    else:
        seed("chiconcuac", "Ferretería Chiconcuac", "Sucursal Centro", "catalog.csv")
