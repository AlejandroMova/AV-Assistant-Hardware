"""Conexión a Postgres + runner de migraciones. M0 de PLAN-DASHBOARD.md.

psycopg3 + SQL plano, sin ORM ni Alembic: 6 tablas no lo justifican. Migraciones =
archivos schema/NNN_*.sql aplicados en orden, registrados en una tabla _migrations.
ponytail: subir a Alembic solo si el schema empieza a cambiar cada semana.

El pool se abre en el lifespan de server.py, no al importar — tests.py importa
server.py (y por lo tanto esto) sin Postgres a la mano.
"""
import logging
import os
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from agent import CANONICAL_FIELDS, Store

log = logging.getLogger("altavision.db")

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://altavision:altavision@localhost:5433/altavision"
)
SCHEMA_DIR = Path(__file__).parent / "schema"
SEED_SUPERADMIN_EMAIL = os.getenv("SEED_SUPERADMIN_EMAIL", "alexmova13@gmail.com")

pool = AsyncConnectionPool(
    DATABASE_URL, min_size=1, max_size=10, open=False,
    kwargs={"row_factory": dict_row},
)


async def query(sql, params=None):
    async with pool.connection() as conn:
        cur = await conn.execute(sql, params)
        return await cur.fetchall()


async def query_one(sql, params=None):
    rows = await query(sql, params)
    return rows[0] if rows else None


async def execute(sql, params=None):
    async with pool.connection() as conn:
        cur = await conn.execute(sql, params)
        return cur.rowcount


# --- Resolución de tienda para el chat (M2) ---
# Caché en proceso con TTL de 60s: sin invalidación explícita a propósito, así
# funciona igual con varias instancias de Railway (ver PLAN-DASHBOARD.md).
# Un cambio de catálogo o de branding tarda <=60s en verse en el chat.
STORE_TTL = 60
_store_cache: dict[str, tuple[float, tuple[Store | None, bool]]] = {}


async def load_store_by_token(qr_token):
    """(store, suspended) de la sucursal cuyo stores.qr_token == qr_token.
    store es None si el token no existe en absoluto. suspended es True cuando la
    tienda sí existe pero su tenant tiene status != 'activo' — distinción que pide
    M9: un token borrado da 404 ("tienda no encontrada"), un tenant suspendido da
    403 ("Servicio no disponible") en vez de confundirse con el mismo 404."""
    now = time.monotonic()
    hit = _store_cache.get(qr_token)
    if hit and now - hit[0] < STORE_TTL:
        return hit[1]

    row = await query_one(
        "SELECT s.id, s.name, s.location, s.language, s.store_map, t.status,"
        "       t.brand_logo_url, t.brand_accent, t.brand_navbar_bg, t.brand_navbar_text"
        "  FROM stores s JOIN tenants t ON t.id = s.tenant_id"
        " WHERE s.qr_token = %s",
        (qr_token,),
    )
    store, suspended = None, False
    if row is not None:
        if row["status"] != "activo":
            suspended = True
        else:
            items = await query(
                "SELECT sku, name, description, category, brand, price, stock, image"
                "  FROM catalog_items WHERE store_id = %s",
                (row["id"],),
            )
            catalog = [_clean_item(it) for it in items]
            store = Store(
                id=str(row["id"]),
                name=row["name"],
                location=row["location"] or "",
                language=row["language"],
                store_map=row["store_map"] or "",
                catalog=catalog,
                catalog_by_sku={it["sku"]: it for it in catalog},
                brand={
                    "logo": row["brand_logo_url"],
                    "accent": row["brand_accent"],
                    "navbar_bg": row["brand_navbar_bg"],
                    "navbar_text": row["brand_navbar_text"],
                },
            )
    result = (store, suspended)
    _store_cache[qr_token] = (now, result)
    return result


async def replace_catalog(store_id, rows, warnings):
    """M3 — reemplaza el catálogo de una tienda: DELETE + INSERT en una sola
    transacción (entra completo o no entra nada). Marca origen 'csv', sella
    catalog_updated_at y guarda los warnings del último parseo para
    /catalog/status. El caché de load_store_by_token (TTL 60s) recoge el cambio
    solo — sin invalidación explícita, igual que con multi-instancia."""
    from psycopg.types.json import Jsonb

    payload = [tuple([store_id, *(r[f] for f in CANONICAL_FIELDS)]) for r in rows]
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM catalog_items WHERE store_id = %s", (store_id,))
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO catalog_items (store_id, sku, name, description,"
                    " category, brand, price, stock, image)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    payload,
                )
            await conn.execute(
                "UPDATE stores SET catalog_source = 'csv', catalog_updated_at = now(),"
                " catalog_warnings = %s WHERE id = %s",
                (Jsonb(warnings), store_id),
            )


def _clean_item(it):
    # price viene como Decimal de Postgres; el catálogo del notebook/CSV usa float.
    # Igualarlo mantiene search_catalog y show_product_card idénticos entre orígenes.
    it = dict(it)
    if it["price"] is not None:
        it["price"] = float(it["price"])
    return it


def migrate():
    """Idempotente. Crea _migrations, aplica los .sql nuevos en orden (cada uno en
    su transacción), y siembra el superadmin si `users` está vacía. Se llama una
    sola vez en el startup, antes de servir — por eso es sync y abre su propia
    conexión en vez de usar el pool async.
    """
    with psycopg.connect(DATABASE_URL, autocommit=False) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS _migrations ("
            " filename text PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        applied = {r[0] for r in conn.execute("SELECT filename FROM _migrations")}

        for path in sorted(SCHEMA_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            log.info("aplicando migración %s", path.name)
            conn.execute(path.read_text(encoding="utf-8"))  # sin params -> multi-statement OK
            conn.execute("INSERT INTO _migrations (filename) VALUES (%s)", (path.name,))
            conn.commit()

        _seed_superadmin(conn)
        conn.commit()


def _seed_superadmin(conn):
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return
    log.info("users vacía — sembrando superadmin %s", SEED_SUPERADMIN_EMAIL)
    conn.execute(
        "INSERT INTO users (email, role, tenant_id) VALUES (%s, 'superadmin', NULL)",
        (SEED_SUPERADMIN_EMAIL,),
    )


if __name__ == "__main__":
    # Self-check: corre la migración contra el DATABASE_URL actual y verifica que
    # las 6 tablas + el superadmin quedaron. Necesita Postgres arriba
    # (docker compose up -d db).
    logging.basicConfig(level=logging.INFO)
    migrate()
    with psycopg.connect(DATABASE_URL) as c:
        tablas = {r[0] for r in c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )}
        faltan = {"tenants", "stores", "users", "catalog_items", "events"} - tablas
        assert not faltan, f"faltan tablas: {faltan}"
        n = c.execute("SELECT count(*) FROM users WHERE role = 'superadmin'").fetchone()[0]
        assert n >= 1, "no se sembró el superadmin"
    print("migración OK —", sorted(tablas))
