"""Retención de `events`. M7 de PLAN-DASHBOARD.md, privacidad LFPDPPP: `events.query`
es texto libre escrito por un cliente y `chat.html` (privacidad.html) promete que no
se guarda para siempre. Borra lo más viejo que EVENTS_RETENTION_DAYS (180 default).

Corre como un cron de Railway (`python retention.py`, diario) — no vive dentro del
proceso de FastAPI: Railway ya da cron jobs a nivel de plataforma, meter un
scheduler (APScheduler, Celery beat) adentro de la app sería reinventar eso.
Sync y con su propia conexión, igual que `db.migrate()` — un cron es un proceso
corto que entra, hace su DELETE y sale; no necesita el pool async del servidor.
"""
import logging
import os

import psycopg

log = logging.getLogger("altavision.retention")

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://altavision:altavision@localhost:5433/altavision"
)
RETENTION_DAYS = int(os.getenv("EVENTS_RETENTION_DAYS", "180"))


def run() -> int:
    with psycopg.connect(DATABASE_URL) as conn:
        cur = conn.execute(
            "DELETE FROM events WHERE ts < now() - %s * interval '1 day'",
            (RETENTION_DAYS,),
        )
        conn.commit()
        return cur.rowcount


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    n = run()
    print(f"retention OK — {n} evento(s) borrado(s) (> {RETENTION_DAYS} días)")
