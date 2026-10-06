"""Planes: features y límites. M6 de PLAN-DASHBOARD.md. Nivel: superadmin cambia,
admin solo ve.

PLAN_FEATURES y PLAN_LIMITS son la ÚNICA fuente de verdad de qué trae cada plan —
todo lo demás (features en /api/me, el 403 de gating, las tarjetas de consumo) lee
de aquí. No hardcodear un límite o una feature en otro archivo.

Tabla y límites ya confirmados con el usuario (PLAN-DASHBOARD.md, sección M6) —
no se vuelve a preguntar.

El backend enforcea (403 si la feature/límite no da); el frontend solo esconde.
Ocultar sin enforcear no es gating, es decoración.

Dos PRODUCTOS, no uno: `assistant` (el asistente QR en tienda) y `quoting` (el
sistema de cotizaciones, mercado US). Son mutuamente excluyentes por plan. Todo
lo que decida qué dashboard se ve lee ESTOS FLAGS, nunca `plan == "quoting"` —
así agregar un plan que traiga ambos productos no obliga a tocar los guards.

El asistente EN LÍNEA (M14) es un tercer producto pero NO es un flag de plan: lo
prende el superadmin por tenant (`tenants.online_enabled`) encima de cualquier plan.
/api/me agrega "online" a `features` cuando está prendido. El plan `en_linea` es
para el tenant que SOLO compra el en línea: sin asistente QR ni cotizaciones, pero
con catálogo, marca y analítica, y sucursales (sin QR) para recoger pedidos.
"""

PLAN_FEATURES = {
    "esencial": {
        "max_stores": 1,
        "max_admin_users": 1,
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": True,       # top búsquedas, horas pico
        "analytics_advanced": False,   # sin resultado, export CSV, carrito y ventas (M11)
        "cross_store_compare": False,
        "catalog_api": False,
        "assistant": True,             # producto: asistente QR en tienda
        "quoting": False,              # producto: cotizaciones
        "chat_photos": False,          # cliente puede mandar foto en el chat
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
        "assistant": True,
        "quoting": False,
        "chat_photos": True,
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
        "assistant": True,
        "quoting": False,
        "chat_photos": True,
    },
    # Producto aparte, vendido por créditos (1 crédito = 1 cotización), no por
    # conversaciones. Trae catálogo porque cotiza CONTRA él, y branding porque el
    # logo del tenant va en el PDF; no trae analítica, que mide conversaciones de
    # un asistente que este plan no tiene.
    "quoting": {
        "max_stores": 1,
        "max_admin_users": 3,
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": False,
        "analytics_advanced": False,
        "cross_store_compare": False,
        "catalog_api": False,
        "assistant": False,
        "quoting": True,
        "chat_photos": False,
    },
    # Solo el asistente en línea (M14): las sucursales existen para recoger pedidos y
    # prestar su catálogo, no tienen asistente QR. Sin límite de sucursales por lo mismo.
    "en_linea": {
        "max_stores": None,
        "max_admin_users": 3,
        "branding": True,
        "catalog_csv": True,
        "analytics_basic": True,
        "analytics_advanced": True,
        "cross_store_compare": False,
        "catalog_api": False,
        "assistant": False,
        "quoting": False,
        "chat_photos": True,
    },
}

# Conversaciones (= sesiones, events.session_id distintas) por TIENDA al mes.
# Mismos números que AV-Landing/AsistentePrecios.jsx (confirmado en el plan).
# Se cuenta y se muestra; no se corta — nadie se queda sin asistente por un
# sábado bueno. Rebasar el límite es señal de venta, no un 403.
#
# `quoting` va en 0 y NO significa "límite cero": ese plan no tiene asistente, así
# que no hay conversaciones que contar (usage_routes salta los planes sin la
# feature `assistant`). Tiene que existir la llave o revienta el self-check de
# abajo — que es justo el que atrapa el `PLAN_LIMITS.get(plan, 0)` silencioso.
# El corte de quoting es por créditos y vive en db.charge_quote, no aquí.
# `en_linea` en 0 por lo mismo: sus sucursales no tienen asistente. El límite del
# asistente en línea lo pone el superadmin a mano (tenants.online_conv_limit).
PLAN_LIMITS = {"esencial": 500, "pro": 1500, "escala": 3000, "quoting": 0, "en_linea": 0}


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


def has(plan: str | None, feature: str) -> bool:
    """¿Este plan trae esta feature? Un plan desconocido no trae nada.
    Es el chequeo que usan los gates de ruta — un `.get().get()` a mano se
    equivoca en el plan None del superadmin."""
    return PLAN_FEATURES.get(plan, {}).get(feature) is True


if __name__ == "__main__":
    # Self-check offline: la tabla confirmada y las funciones derivadas.
    assert set(PLAN_FEATURES) == set(PLAN_LIMITS) == {"esencial", "pro", "escala", "quoting", "en_linea"}
    assert PLAN_LIMITS == {"esencial": 500, "pro": 1500, "escala": 3000, "quoting": 0, "en_linea": 0}

    # Todos los planes declaran exactamente las mismas llaves — un plan al que se
    # le olvida una feature nueva daría False por KeyError silencioso en .get().
    llaves = {frozenset(f) for f in PLAN_FEATURES.values()}
    assert len(llaves) == 1, f"los planes no declaran las mismas features: {llaves}"

    assert features_for("esencial") == ["branding", "catalog_csv", "analytics_basic", "assistant"]
    assert "cross_store_compare" in features_for("escala")
    assert features_for(None) == []
    assert features_for("plan_que_no_existe") == []

    assert limits_for("pro") == {"max_stores": 5, "max_admin_users": 3}
    assert limits_for("escala") == {"max_stores": None, "max_admin_users": None}

    # Los dos productos son mutuamente excluyentes hoy: a lo más uno por plan
    # (`en_linea` no trae ninguno — su producto se prende por tenant, no por plan).
    for nombre, flags in PLAN_FEATURES.items():
        assert not (flags["assistant"] and flags["quoting"]), f"{nombre} trae los dos productos"
    assert not has("en_linea", "assistant") and not has("en_linea", "quoting")

    assert has("quoting", "quoting") and not has("quoting", "assistant")
    assert has("pro", "assistant") and not has("pro", "quoting")
    assert not has(None, "quoting"), "el superadmin (plan None) no debe pasar un gate de feature"

    print("plans offline OK")
