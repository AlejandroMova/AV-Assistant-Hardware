"""Consumo de conversaciones por tienda/mes contra el límite del plan. M6 de
PLAN-DASHBOARD.md ("Conteo de conversaciones por tienda/mes").

Una conversación = una sesión (events.session_id distinto) que mandó al menos un
`user_message` este mes — la misma unidad que la tarjeta de Volumen de M7. No hay
tabla nueva: sale de `events` (instrumentado en M2) agregado contra
plans.PLAN_LIMITS.

Se cuenta y se muestra; no se corta (decisión explícita del usuario, ver M6):
este endpoint nunca da 403 por exceso de cuota — eso sería un corte de servicio
por cuota, que el plan prohíbe construir aquí.

Router aparte de admin_routes.py porque éste lo usan admin Y superadmin (el router
de admin_routes.py cuelga entero de require_superadmin, no sirve para admin).
"""
from datetime import date

from fastapi import APIRouter, Depends

import auth
import db
import plans

router = APIRouter(prefix="/api/usage", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"


@router.get("")
async def usage(user: dict = Depends(auth.current_user)):
    """Admin: consumo de las tiendas de SU tenant (regla de frontera: tenant sale
    del usuario, nunca del request). Superadmin: de todas las tiendas — alimenta
    la columna + badge de 80% en /superadmin."""
    where, params = "", ()
    if user["role"] != "superadmin":
        if not user["tenant_id"]:
            return []
        where, params = " WHERE s.tenant_id = %s", (user["tenant_id"],)

    rows = await db.query(
        "SELECT s.id AS store_id, s.name AS store_name, s.kind,"
        "       t.id AS tenant_id, t.name AS tenant_name, t.plan, t.online_enabled, t.online_conv_limit,"
        "       count(DISTINCT e.session_id) FILTER ("
        "         WHERE e.kind = 'user_message'"
        "           AND e.ts >= date_trunc('month', now())"
        "       ) AS conversaciones"
        "  FROM stores s"
        "  JOIN tenants t ON t.id = s.tenant_id"
        "  LEFT JOIN events e ON e.store_id = s.id" + where +
        " GROUP BY s.id, s.name, s.kind, t.id, t.name, t.plan, t.online_enabled, t.online_conv_limit"
        " ORDER BY t.name, s.name",
        params,
    )
    mes = date.today().strftime("%Y-%m")
    out = []
    for r in rows:
        # Un tenant del plan `quoting` no tiene asistente, así que no tiene
        # conversaciones que contar: aparecería como "0 / 0" y con el badge en 0%,
        # que se lee como "no lo usan" en vez de "esto no aplica". Se omite.
        # El consumo de ESE producto son créditos y vive en el sidebar de /quotes.
        # M14: el asistente en línea cuenta contra su propio límite (lo pone el superadmin y
        # SÍ corta, ver server._limite_alcanzado); apagado no se lista. None = sin límite.
        if r["kind"] == "online":
            if not r["online_enabled"]:
                continue
            limite = r["online_conv_limit"]
        elif not plans.has(r["plan"], "assistant"):
            continue
        else:
            limite = plans.PLAN_LIMITS.get(r["plan"], 0)
        conv = r["conversaciones"] or 0
        pct = round(100 * conv / limite, 1) if limite else 0.0
        out.append({
            "store_id": str(r["store_id"]),
            "store_name": r["store_name"],
            "tenant_id": str(r["tenant_id"]),
            "tenant_name": r["tenant_name"],
            "plan": r["plan"],
            "kind": r["kind"],
            "mes": mes,
            "conversaciones": conv,
            "limite": limite,
            "pct": pct,
        })
    return out


if __name__ == "__main__":
    # Self-check offline (sin DB): el cálculo de pct contra los límites confirmados.
    assert round(100 * 400 / plans.PLAN_LIMITS["esencial"], 1) == 80.0
    assert round(100 * 1500 / plans.PLAN_LIMITS["pro"], 1) == 100.0

    # El plan `quoting` no se cuenta aquí — se filtra por la feature, no por el
    # nombre del plan, para que un plan futuro con los dos productos siga contando.
    assert not plans.has("quoting", "assistant")
    assert plans.has("esencial", "assistant")
    print("usage_routes offline OK")
