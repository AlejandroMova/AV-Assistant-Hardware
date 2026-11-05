"""Analítica por tienda — agregados SQL sobre `events` y `orders`. M7 de
PLAN-DASHBOARD.md + M11 (carrito y ventas).
Nivel: admin, con gating de M6 (`plans.py`).

Todo sale de un solo endpoint, `GET /api/analytics` — sin LLM, sin job nocturno,
sin costo por token (ver "No construir" de M7). `events` ya se puebla desde M2
(`server.py:_event_logger` / `agent.responder_stream`); M11 le agregó los kinds
`card_shown` y `add_to_cart` (ver agent.py y orders_routes.py).

Gating (PLAN_FEATURES de plans.py, única fuente de verdad — no se redefine aquí):
- `analytics_basic` (top búsquedas, horas pico, categorías, volumen) — los tres
  planes lo traen, pero igual se enforcea: si algún día un plan lo apaga, este
  endpoint debe reflejarlo sin que nadie tenga que acordarse de tocar este archivo.
- `analytics_advanced` (sin resultado, export CSV, y desde M11: carrito y ventas)
  — pro/escala. Si el plan no lo trae, esas secciones viajan como `null` (el dato
  NUNCA sale del backend, no es solo un candado de UI) y `?format=csv` da 403.
- El gating corre contra el plan del TENANT DUEÑO de la tienda, no del usuario que
  mira — un superadmin (sin tenant/plan propio) siempre ve todo, como en M9
  ("ver el dashboard de cualquier tenant en modo lectura").

Regla de frontera: `store_id` se valida contra el tenant del usuario igual que en
catalog_routes.py (`_owned_store`) — un admin nunca lee la analítica de otra tienda
ni mandando el id a mano.

Privacidad (LFPDPPP, CLAUDE.md/M7): `events.query` es texto libre de un cliente.
Aquí solo se agrega (GROUP BY / count) — nunca se devuelve una fila cruda de
`events` con su `session_id`, y nunca se guarda ni se loggea nada además de lo que
ya define el plan. `card_shown`/`add_to_cart` (M11) solo guardan un sku, menos
sensible que `query`.

Ventana de retención (M11): `events` se borra a los 180 días (retention.py), pero
`orders` no. Las 4 secciones nuevas de carrito/embudo (`top_cart_adds`,
`shown_not_added`, `attention_time`) heredan esa ventana; `orders_summary` no.
"""
import csv
import io
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

import auth
import db
import plans

router = APIRouter(prefix="/api/analytics", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"

DEFAULT_WINDOW_DAYS = 30


SCOPES = ("todo", "online")  # además de un store_id (M14)


async def _scope(store_id: str, tenant_id: str | None, user: dict) -> dict:
    """Qué se mide: una sucursal (su uuid), el asistente en línea ("online") o todo el tenant
    ("todo"). Valida contra el tenant del usuario como catalog_routes — un admin nunca lee
    otro tenant ni mandando el id a mano; el superadmin pasa ?tenant_id= para "todo"/"online".

    features: del plan del TENANT DUEÑO, salvo superadmin (ve todo) y el en línea, que es
    producto aparte y trae su analítica completa. Zona: la de la tienda; en "todo", la de la
    primera sucursal (ponytail: si un tenant tiene sucursales en zonas distintas, "todo" usa
    una sola)."""
    if store_id in SCOPES:
        if user["role"] == "superadmin":
            if not tenant_id:
                raise HTTPException(400, "falta ?tenant_id=")
            tid = tenant_id
        elif not user["tenant_id"]:
            raise HTTPException(403, "usuario sin tenant")
        else:
            tid = user["tenant_id"]
        kinds = ("tienda", "online") if store_id == "todo" else ("online",)
        rows = await db.query(
            "SELECT s.id, s.name, s.kind, s.timezone, s.tenant_id, s.catalog_mode, s.catalog_store_id, t.plan"
            "  FROM stores s JOIN tenants t ON t.id = s.tenant_id"
            " WHERE s.tenant_id = %s AND s.kind = ANY(%s) AND (s.kind = 'tienda' OR t.online_enabled)"
            " ORDER BY s.kind = 'online', s.created_at",
            (tid, list(kinds)),
        )
        if not rows:
            raise HTTPException(404, "no hay tiendas que medir")
    else:
        rows = await db.query(
            "SELECT s.id, s.name, s.kind, s.timezone, s.tenant_id, s.catalog_mode, s.catalog_store_id, t.plan"
            "  FROM stores s JOIN tenants t ON t.id = s.tenant_id WHERE s.id = %s",
            (store_id,),
        )
        if not rows:
            raise HTTPException(404, "tienda no encontrada")
        if user["role"] != "superadmin" and str(rows[0]["tenant_id"]) != user["tenant_id"]:
            raise HTTPException(403, "esa tienda no es de tu tenant")
    if user["role"] == "superadmin" or store_id == "online" or rows[0]["kind"] == "online":
        features = {"analytics_basic": True, "analytics_advanced": True}
    else:
        features = plans.PLAN_FEATURES.get(rows[0]["plan"], {})
    # Catálogos de donde salen nombre/categoría: el del en línea puede ser prestado.
    cat_ids = set()
    for r in rows:
        if r["kind"] == "online" and r["catalog_mode"] == "todas":
            cat_ids |= {x["id"] for x in await db.query(
                "SELECT id FROM stores WHERE tenant_id = %s AND kind = 'tienda'", (r["tenant_id"],))}
        elif r["kind"] == "online" and r["catalog_mode"] == "sucursal" and r["catalog_store_id"]:
            cat_ids.add(r["catalog_store_id"])
        else:
            cat_ids.add(r["id"])
    nombre = {"todo": "Todo", "online": "En línea"}.get(store_id, rows[0]["name"])
    return {
        "id": store_id if store_id in SCOPES else str(rows[0]["id"]), "name": nombre,
        "store_ids": [r["id"] for r in rows], "cat_ids": list(cat_ids),
        "features": features, "zona": ZoneInfo(rows[0]["timezone"]),
    }


def _parse_range(from_: str | None, to: str | None, zona: ZoneInfo) -> tuple[date, date]:
    try:
        to_d = date.fromisoformat(to) if to else datetime.now(zona).date()
        from_d = date.fromisoformat(from_) if from_ else to_d - timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    except ValueError:
        raise HTTPException(400, "from/to deben ser fechas YYYY-MM-DD")
    if from_d > to_d:
        raise HTTPException(400, "from no puede ser posterior a to")
    return from_d, to_d


async def _sections(store_ids: list, cat_ids: list, from_d: date, to_d: date, advanced: bool,
                    zona: ZoneInfo) -> dict:
    """`store_ids`: de qué tiendas se cuentan los eventos y las órdenes — una sucursal, el
    en línea, o todas las del tenant (M14). `cat_ids`: de qué catálogos salen nombre y
    categoría de un sku (el en línea puede usar el de sus sucursales)."""
    # Un sku por catálogo: con varias tiendas el mismo sku no cuenta doble.
    # Mismo desempate que el chat (db._build_store): el catálogo subido más recientemente.
    catalogo = ("(SELECT DISTINCT ON (ci.sku) ci.sku, ci.name, ci.category"
                " FROM catalog_items ci JOIN stores st ON st.id = ci.store_id"
                " WHERE ci.store_id = ANY(%s::uuid[])"
                " ORDER BY ci.sku, st.catalog_updated_at DESC NULLS LAST, st.created_at DESC)")
    # `ts` se guarda en UTC y la sesión de Postgres está en UTC: el rango, la hora y el
    # día van en la hora de la tienda (stores.timezone). Sin esto, en Chihuahua una
    # pregunta de las 11 salía a las 17 en horas pico.
    # to_d es inclusivo -> el corte real es el día siguiente a medianoche, hora de la tienda.
    lo = datetime.combine(from_d, time(), zona)
    hi = datetime.combine(to_d + timedelta(days=1), time(), zona)

    # Una búsqueda por pregunta del cliente: la primera query del turno (el prompt pone
    # primero sus palabras). Las demás son sinónimos del modelo ("cinta adhesiva",
    # "masking tape") y llenaban la gráfica. El turno de un search = el último
    # user_message de la sesión con id menor (los eventos se insertan en orden).
    # Y una vez por producto en cada conversación: el cliente afina en los turnos
    # siguientes (cinta -> cinta masking -> cinta masking 1 pulgada) y cada respuesta
    # vuelve a buscar. Misma primera palabra en la misma sesión = mismo producto; se
    # queda lo primero que pidió (lo específico ya sale en "Más agregados").
    # ponytail: si el modelo no pone primero las palabras del cliente, sale su reformulación;
    # dos productos distintos con la misma primera palabra en una sesión cuentan como uno.
    top_searches = await db.query(
        "WITH turnos AS ("
        "  SELECT DISTINCT ON (s.session_id, u.id) s.session_id, s.id, lower(s.query) AS query"
        "    FROM events s"
        "    CROSS JOIN LATERAL ("
        "      SELECT max(id) AS id FROM events"
        "       WHERE store_id = s.store_id AND session_id = s.session_id"
        "         AND kind = 'user_message' AND id < s.id) u"
        "   WHERE s.store_id = ANY(%s::uuid[]) AND s.kind = 'search' AND s.query IS NOT NULL"
        "     AND s.ts >= %s AND s.ts < %s"
        "   ORDER BY s.session_id, u.id, s.id"
        "), productos AS ("
        "  SELECT DISTINCT ON (session_id, split_part(query, ' ', 1)) query FROM turnos"
        "   ORDER BY session_id, split_part(query, ' ', 1), id"
        ")"
        "SELECT query, count(*) AS count FROM productos"
        " GROUP BY query ORDER BY count DESC LIMIT 20",
        (store_ids, lo, hi),
    )

    zero_results = None
    if advanced:
        zero_results = await db.query(
            "SELECT lower(query) AS query, count(*) AS count FROM events"
            " WHERE store_id = ANY(%s::uuid[]) AND kind = 'search' AND query IS NOT NULL"
            "   AND results_count = 0 AND ts >= %s AND ts < %s"
            " GROUP BY lower(query) ORDER BY count DESC LIMIT 20",
            (store_ids, lo, hi),
        )

    # Heatmap hora x día: un user_message = un turno de cliente, así una búsqueda
    # con varios tool calls no infla la hora.
    peak_hours = await db.query(
        "SELECT extract(dow FROM local)::int AS dow, extract(hour FROM local)::int AS hour,"
        "       count(*) AS count"
        "  FROM events, timezone(%s, ts) AS local"
        " WHERE store_id = ANY(%s::uuid[]) AND kind = 'user_message'"
        "    AND ts >= %s AND ts < %s"
        " GROUP BY dow, hour ORDER BY dow, hour",
        (zona.key, store_ids, lo, hi),
    )

    # jsonb_array_elements_text() en el FROM ya es LATERAL implícito, pero el JOIN
    # explícito a catalog_items tiene más precedencia que la coma con events —
    # sin CROSS JOIN LATERAL explícito, Postgres no ve "e" disponible ahí (probado).
    categories = await db.query(
        "SELECT coalesce(ci.category, 'Sin categoría') AS category, count(*) AS count"
        "  FROM events e"
        "  CROSS JOIN LATERAL jsonb_array_elements_text(e.skus) AS sku"
        f"  JOIN {catalogo} ci ON ci.sku = sku"
        " WHERE e.store_id = ANY(%s::uuid[]) AND e.kind = 'search' AND e.skus IS NOT NULL"
        "   AND e.ts >= %s AND e.ts < %s"
        " GROUP BY ci.category ORDER BY count DESC LIMIT 20",
        (cat_ids, store_ids, lo, hi),
    )

    volume = await db.query(
        "SELECT timezone(%s, ts)::date AS day,"
        "       count(DISTINCT session_id) AS conversations, count(*) AS messages"
        "  FROM events WHERE store_id = ANY(%s::uuid[]) AND kind = 'user_message'"
        "    AND ts >= %s AND ts < %s"
        " GROUP BY day ORDER BY day",
        (zona.key, store_ids, lo, hi),
    )

    # Resueltas vs. al vendedor (`handoff`, ver <simple_or_complex> en agent.py).
    # Todos los planes: es el número que dice cuánto trabajo le quita el
    # asistente al mostrador. Por sesión, no por mensaje.
    handoffs = await db.query_one(
        "SELECT count(DISTINCT session_id) FILTER (WHERE kind = 'user_message') AS conversations,"
        "       count(DISTINCT session_id) FILTER (WHERE kind = 'handoff') AS handed_off"
        "  FROM events WHERE store_id = ANY(%s::uuid[]) AND kind IN ('user_message', 'handoff')"
        "   AND ts >= %s AND ts < %s",
        (store_ids, lo, hi),
    )

    # Qué se manda al vendedor: el mensaje del cliente en ese turno. Texto libre,
    # así que casi todo sale con count 1 -- es más una lista que un ranking.
    handoff_topics = await db.query(
        "SELECT lower(query) AS query, count(*) AS count FROM events"
        " WHERE store_id = ANY(%s::uuid[]) AND kind = 'handoff' AND query IS NOT NULL"
        "   AND ts >= %s AND ts < %s"
        " GROUP BY lower(query) ORDER BY count DESC, max(ts) DESC LIMIT 20",
        (store_ids, lo, hi),
    )

    # M11 — carrito y ventas, las 4 gateadas por `advanced` igual que zero_results.
    top_cart_adds = None
    shown_not_added = None
    orders_summary = None
    attention_time = None
    if advanced:
        top_cart_adds = await db.query(
            "SELECT e.skus->>0 AS sku, coalesce(ci.name, e.skus->>0) AS name,"
            "       count(DISTINCT e.session_id) AS count"
            "  FROM events e"
            f"  LEFT JOIN {catalogo} ci ON ci.sku = e.skus->>0"
            " WHERE e.store_id = ANY(%s::uuid[]) AND e.kind = 'add_to_cart' AND e.ts >= %s AND e.ts < %s"
            " GROUP BY e.skus->>0, ci.name ORDER BY count DESC LIMIT 20",
            (cat_ids, store_ids, lo, hi),
        )

        # "Se muestra pero no se agrega": sesiones donde ese sku se pintó
        # (card_shown) y en esa MISMA sesión nunca se agregó (add_to_cart). El
        # count es en cuántas sesiones pasó, no cuántas veces se pintó la card.
        shown_not_added = await db.query(
            "WITH shown AS ("
            "  SELECT DISTINCT session_id, skus->>0 AS sku FROM events"
            "   WHERE store_id = ANY(%s::uuid[]) AND kind = 'card_shown' AND ts >= %s AND ts < %s"
            "), added AS ("
            "  SELECT DISTINCT session_id, skus->>0 AS sku FROM events"
            "   WHERE store_id = ANY(%s::uuid[]) AND kind = 'add_to_cart' AND ts >= %s AND ts < %s"
            ")"
            "SELECT shown.sku AS sku, coalesce(ci.name, shown.sku) AS name, count(*) AS count"
            "  FROM shown"
            "  LEFT JOIN added ON added.session_id = shown.session_id AND added.sku = shown.sku"
            f"  LEFT JOIN {catalogo} ci ON ci.sku = shown.sku"
            " WHERE added.sku IS NULL"
            " GROUP BY shown.sku, ci.name ORDER BY count DESC LIMIT 20",
            (store_ids, lo, hi, store_ids, lo, hi, cat_ids),
        )

        # Ordenado vs. completado lado a lado — la brecha entre ambos delata si
        # el mostrador no está cerrando las órdenes en el tablero (orders_routes).
        orders_summary = await db.query_one(
            "SELECT count(*) AS orders_created,"
            "       count(*) FILTER (WHERE status = 'completed') AS orders_completed,"
            "       coalesce(sum(total), 0)::float8 AS sales_created,"
            "       coalesce(sum(total) FILTER (WHERE status = 'completed'), 0)::float8 AS sales_completed,"
            "       coalesce(avg(total), 0)::float8 AS ticket_created,"
            "       coalesce(avg(total) FILTER (WHERE status = 'completed'), 0)::float8 AS ticket_completed"
            "  FROM orders WHERE store_id = ANY(%s::uuid[]) AND created_at >= %s AND created_at < %s"
            "   AND status <> 'cancelled'",  # una cancelada no es una orden por cerrar
            (store_ids, lo, hi),
        )

        # Tiempo de atención: primer -> último user_message de la sesión.
        # Sesiones de un solo mensaje se excluyen (duración 0 no es medible).
        attention_time = await db.query_one(
            "WITH sesiones AS ("
            "  SELECT session_id, extract(epoch FROM max(ts) - min(ts)) AS segundos"
            "    FROM events WHERE store_id = ANY(%s::uuid[]) AND kind = 'user_message'"
            "      AND ts >= %s AND ts < %s"
            "   GROUP BY session_id HAVING count(*) > 1"
            ")"
            "SELECT count(*) AS sessions,"
            "       coalesce(avg(segundos), 0)::float8 AS avg_seconds,"
            "       coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY segundos), 0)::float8 AS median_seconds"
            "  FROM sesiones",
            (store_ids, lo, hi),
        )

    # Prototipo Américas: solo si hay pedidos por confirmar en el rango. Va en todos los planes:
    # depende del interruptor del superadmin, no del plan.
    resumen = await db.query_one(
        "SELECT count(*) AS recibidos,"
        "       count(*) FILTER (WHERE status IN ('taken', 'completed')) AS confirmados,"
        "       count(*) FILTER (WHERE status = 'cancelled') AS cancelados,"
        "       count(*) FILTER (WHERE status = 'pending') AS sin_confirmar"
        "  FROM orders WHERE payment = 'acordar' AND store_id = ANY(%s::uuid[])"
        "   AND created_at >= %s AND created_at < %s",
        (store_ids, lo, hi),
    )
    confirmacion = None
    if resumen["recibidos"]:
        productos = await db.query(
            "SELECT l->>'sku' AS sku, max(l->>'name') AS name, count(*) AS veces, sum((l->>'qty')::int) AS piezas"
            "  FROM orders o, jsonb_array_elements(o.lines) l"
            " WHERE o.payment = 'acordar' AND o.status = 'cancelled' AND o.store_id = ANY(%s::uuid[])"
            "   AND o.created_at >= %s AND o.created_at < %s"
            " GROUP BY 1 ORDER BY veces DESC, piezas DESC LIMIT 10",
            (store_ids, lo, hi),
        )
        motivos = await db.query(
            "SELECT cancel_reason AS motivo, count(*) AS veces FROM orders"
            " WHERE payment = 'acordar' AND status = 'cancelled' AND store_id = ANY(%s::uuid[])"
            "   AND created_at >= %s AND created_at < %s GROUP BY 1 ORDER BY veces DESC",
            (store_ids, lo, hi),
        )
        confirmacion = {**resumen, "productos": productos, "motivos": motivos}

    return {
        "confirmacion": confirmacion,
        "top_searches": top_searches,
        "zero_results": zero_results,
        "peak_hours": peak_hours,
        "categories": categories,
        "volume": volume,
        "top_cart_adds": top_cart_adds,
        "shown_not_added": shown_not_added,
        "orders_summary": orders_summary,
        "attention_time": attention_time,
        "handoffs": handoffs,
        "handoff_topics": handoff_topics,
    }


@router.get("")
async def analytics(
    store_id: str,  # uuid de una sucursal, "online" o "todo" (M14)
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
    format: str = Query("json", pattern="^(json|csv)$"),
    tenant_id: str | None = Query(None),  # superadmin, con "online"/"todo"
    user: dict = Depends(auth.current_user),
):
    scope = await _scope(store_id, tenant_id, user)
    features = scope["features"]
    if not features.get("analytics_basic"):
        raise HTTPException(403, "el plan de este tenant no incluye analítica")
    advanced = bool(features.get("analytics_advanced"))
    zona = scope["zona"]
    from_d, to_d = _parse_range(from_, to, zona)
    args = (scope["store_ids"], scope["cat_ids"], from_d, to_d)

    if format == "csv":
        if not advanced:
            raise HTTPException(403, "exportar CSV requiere el plan pro o escala")
        data = await _sections(*args, advanced=True, zona=zona)
        return _csv_response(scope["name"], from_d, to_d, data)

    data = await _sections(*args, advanced=advanced, zona=zona)
    return {
        "store_id": scope["id"],
        "store_name": scope["name"],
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
        ("handoff_topics", ("query", "count")),
        ("categories", ("category", "count")),
        ("top_cart_adds", ("sku", "name", "count")),
        ("shown_not_added", ("sku", "name", "count")),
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
    w.writerow([])
    os_ = data["orders_summary"] or {}
    w.writerow(["orders_summary", "orders_created", "orders_completed", "sales_created",
                "sales_completed", "ticket_created", "ticket_completed"])
    w.writerow(["", os_.get("orders_created", 0), os_.get("orders_completed", 0),
                os_.get("sales_created", 0), os_.get("sales_completed", 0),
                os_.get("ticket_created", 0), os_.get("ticket_completed", 0)])
    w.writerow([])
    at_ = data["attention_time"] or {}
    w.writerow(["attention_time", "sessions", "avg_seconds", "median_seconds"])
    w.writerow(["", at_.get("sessions", 0), at_.get("avg_seconds", 0), at_.get("median_seconds", 0)])
    w.writerow([])
    ho_ = data["handoffs"] or {}
    w.writerow(["handoffs", "conversations", "handed_off"])
    w.writerow(["", ho_.get("conversations", 0), ho_.get("handed_off", 0)])
    fname = f"analitica_{store_name.lower().replace(' ', '_')}_{from_d}_{to_d}.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


if __name__ == "__main__":
    # Self-check offline (sin DB): parseo de rango de fechas y el CSV de un dataset
    # armado a mano.
    MX = ZoneInfo("America/Mexico_City")
    d1, d2 = _parse_range(None, None, MX)
    assert d2 == datetime.now(MX).date() and (d2 - d1).days == DEFAULT_WINDOW_DAYS - 1

    d1, d2 = _parse_range("2026-01-01", "2026-01-31", MX)
    assert (d1, d2) == (date(2026, 1, 1), date(2026, 1, 31))

    try:
        _parse_range("2026-02-01", "2026-01-01", MX)
        raise SystemExit("FALLO: aceptó from > to")
    except HTTPException as e:
        assert e.status_code == 400

    try:
        _parse_range("no-es-fecha", None, MX)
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
            # M11
            "top_cart_adds": [{"sku": "PT-1", "name": "Pintura blanca", "count": 4}],
            "shown_not_added": [{"sku": "PT-2", "name": "Pintura azul", "count": 2}],
            "orders_summary": {"orders_created": 3, "orders_completed": 2, "sales_created": 900.0,
                                "sales_completed": 600.0, "ticket_created": 300.0, "ticket_completed": 300.0},
            "attention_time": {"sessions": 5, "avg_seconds": 120.0, "median_seconds": 90.0},
            "handoffs": {"conversations": 10, "handed_off": 3},
            "handoff_topics": [{"query": "tengo humedad en el techo", "count": 2}],
        },
    )
    body = resp.body.decode()
    assert "handed_off" in body and "tengo humedad en el techo" in body
    assert "pintura" in body and "soldadora" in body and "conversations" in body
    assert "Pintura blanca" in body and "Pintura azul" in body
    assert "orders_summary" in body and "900.0" in body
    assert "attention_time" in body and "median_seconds" in body

    # orders_summary/attention_time como None (plan sin analytics_advanced) no
    # debe tronar — mismo contrato que zero_results: se imprime la fila en 0.
    resp2 = _csv_response(
        "Tienda X", date(2026, 1, 1), date(2026, 1, 2),
        {
            "top_searches": [], "zero_results": None, "categories": [],
            "peak_hours": [], "volume": [],
            "top_cart_adds": None, "shown_not_added": None,
            "orders_summary": None, "attention_time": None,
            "handoffs": None, "handoff_topics": [],
        },
    )
    assert "orders_summary" in resp2.body.decode()

    print("analytics_routes offline OK")
