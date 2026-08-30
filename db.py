"""Conexión a Postgres + runner de migraciones. M0 de PLAN-DASHBOARD.md.

psycopg3 + SQL plano, sin ORM ni Alembic: 6 tablas no lo justifican. Migraciones =
archivos schema/NNN_*.sql aplicados en orden, registrados en una tabla _migrations.
ponytail: subir a Alembic solo si el schema empieza a cambiar cada semana.

El pool se abre en el lifespan de server.py, no al importar — tests.py importa
server.py (y por lo tanto esto) sin Postgres a la mano.
"""
import logging
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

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
