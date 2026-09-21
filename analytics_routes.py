"""Analítica por tienda — agregados SQL sobre `events`. M7 de PLAN-DASHBOARD.md.
Nivel: admin, con gating de M6 (`plans.py`).

Todo sale de un solo endpoint, `GET /api/analytics`, con 5 secciones — sin LLM, sin
job nocturno, sin costo por token (ver "No construir" de M7). `events` ya se puebla
desde M2 (`server.py:_event_logger` / `agent.responder_stream`).

Gating (PLAN_FEATURES de plans.py, única fuente de verdad — no se redefine aquí):
- `analytics_basic` (top búsquedas, horas pico, categorías, volumen) — los tres
  planes lo traen, pero igual se enforcea: si algún día un plan lo apaga, este
  endpoint debe reflejarlo sin que nadie tenga que acordarse de tocar este archivo.
- `analytics_advanced` (sin resultado, export CSV) — pro/escala. Si el plan no lo
  trae, `zero_results` viaja como `null` (el dato NUNCA sale del backend, no es solo
  un candado de UI) y `?format=csv` da 403.
- El gating corre contra el plan del TENANT DUEÑO de la tienda, no del usuario que
  mira — un superadmin (sin tenant/plan propio) siempre ve todo, como en M9
  ("ver el dashboard de cualquier tenant en modo lectura").

Regla de frontera: `store_id` se valida contra el tenant del usuario igual que en
catalog_routes.py (`_owned_store`) — un admin nunca lee la analítica de otra tienda
ni mandando el id a mano.

Privacidad (LFPDPPP, CLAUDE.md/M7): `events.query` es texto libre de un cliente.
Aquí solo se agrega (GROUP BY / count) — nunca se devuelve una fila cruda de
`events` con su `session_id`, y nunca se guarda ni se loggea nada además de lo que
ya define el plan.
"""
import csv
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

import auth
import db
import plans

router = APIRouter(prefix="/api/analytics", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"

DEFAULT_WINDOW_DAYS = 30


async def _store_and_features(store_id: str, user: dict) -> tuple[dict, dict]:
    """Valida la tienda contra el tenant del usuario (como catalog_routes) y
    regresa (store_row, features) — features sale del plan del TENANT DUEÑO de la
    tienda, salvo superadmin, que ve todo sin depender de ningún plan."""
    row = await db.query_one(
        "SELECT s.id, s.name, s.tenant_id, t.plan FROM stores s"
        " JOIN tenants t ON t.id = s.tenant_id WHERE s.id = %s",
        (store_id,),
    )
    if row is None:
        raise HTTPException(404, "tienda no encontrada")
    if user["role"] != "superadmin" and str(row["tenant_id"]) != user["tenant_id"]:
        raise HTTPException(403, "esa tienda no es de tu tenant")
    features = (
        {"analytics_basic": True, "analytics_advanced": True}
        if user["role"] == "superadmin"
        else plans.PLAN_FEATURES.get(row["plan"], {})
    )
    return row, features


def _parse_range(from_: str | None, to: str | None) -> tuple[date, date]:
    try:
        to_d = date.fromisoformat(to) if to else date.today()
        from_d = date.fromisoformat(from_) if from_ else to_d - timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    except ValueError:
        raise HTTPException(400, "from/to deben ser fechas YYYY-MM-DD")
    if from_d > to_d:
        raise HTTPException(400, "from no puede ser posterior a to")
    return from_d, to_d


async def _sections(store_id: str, from_d: date, to_d: date, include_zero_results: bool) -> dict:
    # to_d es inclusivo -> el corte real es el día siguiente a medianoche.
    lo, hi = from_d, to_d + timedelta(days=1)

    top_searches = await db.query(
        "SELECT lower(query) AS query, count(*) AS count FROM events"
        " WHERE store_id = %s AND kind = 'search' AND query IS NOT NULL"
        "   AND ts >= %s AND ts < %s"
        " GROUP BY lower(query) ORDER BY count DESC LIMIT 20",
        (store_id, lo, hi),
    )

    zero_results = None
    if include_zero_results:
        zero_results = await db.query(
            "SELECT lower(query) AS query, count(*) AS count FROM events"
            " WHERE store_id = %s AND kind = 'search' AND query IS NOT NULL"
            "   AND results_count = 0 AND ts >= %s AND ts < %s"
            " GROUP BY lower(query) ORDER BY count DESC LIMIT 20",
            (store_id, lo, hi),
        )

    # Heatmap hora x día: un user_message = un turno de cliente, así una búsqueda
    # con varios tool calls no infla la hora.
    peak_hours = await db.query(
        "SELECT extract(dow FROM ts)::int AS dow, extract(hour FROM ts)::int AS hour,"
        "       count(*) AS count"
        "  FROM events WHERE store_id = %s AND kind = 'user_message'"
        "    AND ts >= %s AND ts < %s"
        " GROUP BY dow, hour ORDER BY dow, hour",
        (store_id, lo, hi),
    )

    # jsonb_array_elements_text() en el FROM ya es LATERAL implícito, pero el JOIN
    # explícito a catalog_items tiene más precedencia que la coma con events —
    # sin CROSS JOIN LATERAL explícito, Postgres no ve "e" disponible ahí (probado).
    categories = await db.query(
        "SELECT coalesce(ci.category, 'Sin categoría') AS category, count(*) AS count"
        "  FROM events e"
        "  CROSS JOIN LATERAL jsonb_array_elements_text(e.skus) AS sku"
        "  JOIN catalog_items ci ON ci.store_id = e.store_id AND ci.sku = sku"
        " WHERE e.store_id = %s AND e.kind = 'search' AND e.skus IS NOT NULL"
        "   AND e.ts >= %s AND e.ts < %s"
        " GROUP BY ci.category ORDER BY count DESC LIMIT 20",
        (store_id, lo, hi),
    )

    volume = await db.query(
        "SELECT date_trunc('day', ts)::date AS day,"
        "       count(DISTINCT session_id) AS conversations, count(*) AS messages"
        "  FROM events WHERE store_id = %s AND kind = 'user_message'"
        "    AND ts >= %s AND ts < %s"
        " GROUP BY day ORDER BY day",
        (store_id, lo, hi),
    )

    return {
        "top_searches": top_searches,
        "zero_results": zero_results,
        "peak_hours": peak_hours,
        "categories": categories,
        "volume": volume,
    }


@router.get("")
async def analytics(
    store_id: str,
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    format: str = Query("json", pattern="^(json|csv)$"),
    user: dict = Depends(auth.current_user),
):
    store, features = await _store_and_features(store_id, user)
    if not features.get("analytics_basic"):
        raise HTTPException(403, "el plan de este tenant no incluye analítica")
    advanced = bool(features.get("analytics_advanced"))
    from_d, to_d = _parse_range(from_, to)

    if format == "csv":
        if not advanced:
            raise HTTPException(403, "exportar CSV requiere el plan pro o escala")
        data = await _sections(store_id, from_d, to_d, include_zero_results=True)
        return _csv_response(store["name"], from_d, to_d, data)

    data = await _sections(store_id, from_d, to_d, include_zero_results=advanced)
    return {
        "store_id": str(store["id"]),
        "store_name": store["name"],
        "from": from_d.isoformat(),
        "to": to_d.isoformat(),
        "analytics_advanced": advanced,
        **data,
    }


def _csv_response(store_name: str, from_d: date, to_d: date, data: dict) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["tienda", store_name, "desde", from_d.isoformat(), "hasta", to_d.isoformat()])
    for section, cols in (
        ("top_searches", ("query", "count")),
        ("zero_results", ("query", "count")),
        ("categories", ("category", "count")),
    ):
        w.writerow([])
        w.writerow([section, *cols])
        for row in data[section] or []:
            w.writerow([row[c] for c in cols])
    w.writerow([])
    w.writerow(["peak_hours", "dow", "hour", "count"])
    for row in data["peak_hours"]:
        w.writerow(["", row["dow"], row["hour"], row["count"]])
    w.writerow([])
    w.writerow(["volume", "day", "conversations", "messages"])
    for row in data["volume"]:
        w.writerow(["", row["day"], row["conversations"], row["messages"]])
    fname = f"analitica_{store_name.lower().replace(' ', '_')}_{from_d}_{to_d}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


if __name__ == "__main__":
    # Self-check offline (sin DB): parseo de rango de fechas y el CSV de un dataset
    # armado a mano.
    d1, d2 = _parse_range(None, None)
    assert d2 == date.today() and (d2 - d1).days == DEFAULT_WINDOW_DAYS - 1

    d1, d2 = _parse_range("2026-01-01", "2026-01-31")
    assert (d1, d2) == (date(2026, 1, 1), date(2026, 1, 31))

    try:
        _parse_range("2026-02-01", "2026-01-01")
        raise SystemExit("FALLO: aceptó from > to")
    except HTTPException as e:
        assert e.status_code == 400

    try:
        _parse_range("no-es-fecha", None)
        raise SystemExit("FALLO: aceptó una fecha inválida")
    except HTTPException as e:
        assert e.status_code == 400

    resp = _csv_response(
        "Tienda X", date(2026, 1, 1), date(2026, 1, 2),
        {
            "top_searches": [{"query": "pintura", "count": 3}],
            "zero_results": [{"query": "soldadora", "count": 1}],
            "categories": [{"category": "Pintura", "count": 3}],
            "peak_hours": [{"dow": 1, "hour": 10, "count": 2}],
            "volume": [{"day": date(2026, 1, 1), "conversations": 2, "messages": 5}],
        },
    )
    body = resp.body.decode()
    assert "pintura" in body and "soldadora" in body and "conversations" in body
    print("analytics_routes offline OK")
