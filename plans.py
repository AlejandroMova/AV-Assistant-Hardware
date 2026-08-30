"""Planes: features y límites. M6 de PLAN-DASHBOARD.md. Nivel: superadmin cambia,
admin solo ve.

PLAN_FEATURES y PLAN_LIMITS son la ÚNICA fuente de verdad de qué trae cada plan —
todo lo demás (features en /api/me, el 403 de gating, las tarjetas de consumo) lee
de aquí. No hardcodear un límite o una feature en otro archivo.

Tabla y límites ya confirmados con el usuario (PLAN-DASHBOARD.md, sección M6) —
no se vuelve a preguntar.

El backend enforcea (403 si la feature/límite no da); el frontend solo esconde.
Ocultar sin enforcear no es gating, es decoración.
"""

PLAN_FEATURES = {
    "esencial": {
        "max_stores": 1,
        "max_admin_users": 1,
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": True,       # top búsquedas, horas pico
        "analytics_advanced": False,   # sin resultado, export CSV
        "cross_store_compare": False,
        "catalog_api": False,
    },
    "pro": {
        "max_stores": 5,
        "max_admin_users": 3,
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": True,
        "analytics_advanced": True,
        "cross_store_compare": False,
        "catalog_api": False,
    },
    "escala": {
        "max_stores": None,        # ilimitadas
        "max_admin_users": None,   # ilimitados
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": True,
        "analytics_advanced": True,
        "cross_store_compare": True,
        "catalog_api": True,
    },
}

# Conversaciones (= sesiones, events.session_id distintas) por TIENDA al mes.
# Mismos números que AV-Landing/AsistentePrecios.jsx (confirmado en el plan).
# Se cuenta y se muestra; no se corta — nadie se queda sin asistente por un
# sábado bueno. Rebasar el límite es señal de venta, no un 403.
PLAN_LIMITS = {"esencial": 500, "pro": 1500, "escala": 3000}


def features_for(plan: str | None) -> list[str]:
    """Nombres de las features en ON para ese plan — lo que /api/me.features
    expone. Un plan None/desconocido (p.ej. superadmin, que no tiene tenant)
    no trae ninguna."""
    flags = PLAN_FEATURES.get(plan, {})
    return [k for k, v in flags.items() if v is True]


def limits_for(plan: str | None) -> dict:
    """Los valores numéricos del plan (max_stores, max_admin_users) — None
    significa ilimitado."""
    flags = PLAN_FEATURES.get(plan, {})
    return {"max_stores": flags.get("max_stores"), "max_admin_users": flags.get("max_admin_users")}


if __name__ == "__main__":
    # Self-check offline: la tabla confirmada y las dos funciones derivadas.
    assert set(PLAN_FEATURES) == set(PLAN_LIMITS) == {"esencial", "pro", "escala"}
    assert PLAN_LIMITS == {"esencial": 500, "pro": 1500, "escala": 3000}

    assert features_for("esencial") == ["branding", "catalog_csv", "analytics_basic"]
    assert "cross_store_compare" in features_for("escala")
    assert features_for(None) == []
    assert features_for("plan_que_no_existe") == []

    assert limits_for("pro") == {"max_stores": 5, "max_admin_users": 3}
    assert limits_for("escala") == {"max_stores": None, "max_admin_users": None}

    print("plans offline OK")
