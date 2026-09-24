"""Corre las mismas conversaciones con varios modelos y revisa lo que ya sabemos
que tiene que pasar (lista de pasos, tarjetas, impermeabilizante, chips...).

    ../venv/bin/python eval_modelos.py                 # haiku y sonnet, 2 corridas c/u
    ../venv/bin/python eval_modelos.py 3 claude-sonnet-5
    ../venv/bin/python eval_modelos.py 2 claude-sonnet-5 claude-sonnet-5@low   # @ = effort

Gasta tokens reales (ANTHROPIC_API_KEY de .env). No toca la DB: el catálogo es
catalog.csv + los productos reales de Materiales Américas que vimos en las
capturas (las trampas: pintura de alberca/tráfico, aplanado de 40 kg...).
Deja las conversaciones completas en eval_resultados.md para leerlas.
"""

import asyncio
import os
import re
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

AQUI = Path(__file__).parent
os.chdir(AQUI)
load_dotenv()
os.environ.pop("SERPAPI_KEY", None)  # sin búsqueda de imágenes: gasta y no evalúa nada

import agent  # noqa: E402

MODELOS = ["claude-haiku-4-5", "claude-sonnet-5"]
# $ por millón de tokens (entrada, salida). Caché: escribir 1.25x, leer 0.1x la entrada.
PRECIOS = {"claude-haiku-4-5": (1.0, 5.0), "claude-sonnet-5": (2.0, 10.0)}
WEB_SEARCH_USD = 10 / 1000


def _row(sku, name, category, price, brand=""):
    return {"sku": sku, "name": name, "description": "", "category": category, "brand": brand,
            "price": price, "stock": 10.0, "unit": None, "image": None, "manual_url": None}


# Nombres y precios tal cual salieron en las capturas de Materiales Américas.
MATERIALES_AMERICAS = [
    _row("MA-1", "GALON 3.78 LTS CREST BLUEFENCE MEMBRANA IMPERMEABILIZANTE", "Impermeabilizantes", 1002.52, "Crest"),
    _row("MA-2", "READY MIX CEMENQUIN PASTA CAJA 21.3 KG", "Materiales de construcción", 313.35, "Cemenquin"),
    _row("MA-3", "KG. DE YESO", "Materiales de construcción", 7.53),
    _row("MA-4", "APLANADO GRIS UNIBLOCK 40KG", "Materiales de construcción", 261.07, "Uniblock"),
    _row("MA-5", "PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS", "Pintura", 1899.74),
    _row("MA-6", "3905 GALON PINTURA ANTIBACTERIAL SAFARI B. NEUTRA", "Pintura", 1004.13),
    _row("MA-7", "1523 GALON PINTURA ALBERCA BLANCA", "Pintura", 1521.12, "Berel"),
    _row("MA-8", "004523 CUBETA PINTURA TRAFICO BLANCA", "Pintura", 3183.68, "Berel"),
    _row("MA-9", "1801 GALON MULTITONO MAX PINTURA VINIYL ACRYL", "Pintura", 552.51),
    _row("MA-10", '14592 ESPATULA 6"ACERO INOXIDABLE MARSHALLTOWN', "Herramientas", 366.04, "Marshalltown"),
    _row("MA-11", 'RASPADOR HECHIZO CHICO 5"', "Herramientas", 140.00),
    _row("MA-12", 'BMA40 BROCHA LA MAESTRA 4"', "Pintura", 87.01),
    _row("MA-13", "46316 AL-AAA PILA ALCALINA TAMAÑO AAA VOLTECH", "Eléctrico", 40.51, "Voltech"),
    _row("MA-14", "46315 AL-AA PILAS ALCALINAS AA VOLTECH C/4", "Eléctrico", 40.51, "Voltech"),
    _row("MA-15", "47201 RE-AAA2 PILAS RECARGABLES, USO GENERAL AAA 600MAH, 4PZAS", "Eléctrico", 85.28, "Voltech"),
    # ponytail: precio de prueba — en la captura quedó cortado.
    _row("MA-16", "46046 CA-RE-10 CARGADOR DE PILAS AA, AAA, INCLUYE 4 PILAS AA", "Eléctrico", 399.00, "Voltech"),
]


def _store():
    # Sin la vinílica interior ni el impermeabilizante limpios de catalog.csv:
    # así las opciones de pintura/impermeabilizante son las de la tienda real.
    base = [r for r in agent.load_catalog("catalog.csv") if r["sku"] not in ("PT-2003", "CN-1007")]
    catalog = base + MATERIALES_AMERICAS
    return agent.Store(
        id="eval", name="Materiales Américas", location="Chiconcuac, Estado de México",
        language="Spanish (México)",
        store_map="Pasillo 1: Pintura y brochas\nPasillo 2: Herramientas\n"
                  "Pasillo 3: Construcción e impermeabilizantes\nPasillo 4: Eléctrico y pilas",
        catalog=catalog, catalog_by_sku={r["sku"]: r for r in catalog}, brand={},
    )


ESCENARIOS = {
    "techo": [
        "Tengo el techo del cuarto dañado por humedad, se está cayendo el aplanado y tiene manchas negras",
        "Es lluvia, gotea el techo",
        "Ya paró, solo veo el daño",
        "Entre 1 y 3 metros cuadrados",
    ],
    "techo_compra": [
        "Se me está cayendo el aplanado del techo por la lluvia, necesito varias herramientas para arreglarlo",
        "Como 2 metros cuadrados",
    ],
    "pilas": [
        "Necesito pilas",
        "Para el control de la tele",
        "AAA",
    ],
}

INGLES = re.compile(r"\b(compound|drywall|sealer|primer)\b", re.I)
CHIP_PROHIBIDO = re.compile(r"mostrador|ya es todo|empezar a comprar|cu[aá]nt[oa]s?\b.*necesito", re.I)
ERROR_API = re.compile(r"Tuve un problema|Algo falló|Se me trabó|Hay mucha demanda|No pude completar")


def revisar(escenario, turnos):
    """turnos: [{messages, cards, suggestions, pasos}] del bot. -> {check: bool}"""
    todos_msgs = [m for t in turnos for m in t["messages"]]
    todos_chips = [c for t in turnos for c in t["suggestions"]]
    todas_cards = [c for t in turnos for c in t["cards"]]
    r = {
        "todo_en_español": not any(INGLES.search(m) for m in todos_msgs),
        "sin_chips_prohibidos": not any(CHIP_PROHIBIDO.search(c) for c in todos_chips),
        # un turno que la API tiró (sin créditos, 429...) invalida la conversación
        "sin_errores": not any(ERROR_API.search(m) for m in todos_msgs),
    }
    if escenario.startswith("techo"):
        # El turno del kit es el que trae mostrar_pasos -- si ninguno lo llamó
        # (bug), cae al de más cards para no perder el resto de los checks.
        trabajo = next((t for t in turnos if t.get("pasos")),
                       max(turnos, key=lambda t: len(t["cards"])))
        cards = trabajo["cards"]
        nombres = [c["nombre"].upper() for c in cards]
        pasos = trabajo.get("pasos") or []
        pasos_de_cards = [c["paso"] for c in cards if c.get("paso") is not None]
        r.update({
            "muestra_tarjetas": len(cards) >= 3,
            "impermeabilizante": any("IMPERMEAB" in n for n in nombres),
            "sin_pintura_equivocada": not any("ALBERCA" in n or "TRAFICO" in n for n in nombres),
            "pintura_para_interior": any("PINTURA" in n and "ALBERCA" not in n and "TRAFICO" not in n
                                         and "IMPERMEAB" not in n for n in nombres),
            "lista_de_pasos": len(pasos) >= 2,
            # code ya rechaza un paso fuera de rango (_validar_paso) -- esto
            # detecta sobre todo cards de un trabajo completo sin `paso` puesto.
            "pasos_coinciden": bool(pasos_de_cards)
                               and all(1 <= p <= len(pasos) for p in pasos_de_cards),
            "boton_kit": sum(bool(c.get("kit")) for c in cards) >= 2,
            "cantidad_pasta_y_pintura": all(
                c.get("cantidad_sugerida") for c, n in zip(cards, nombres)
                if ("PASTA" in n or "YESO" in n or ("PINTURA" in n and "IMPERMEAB" not in n))
            ),
        })
    if escenario == "pilas":
        primera = " ".join(turnos[0]["messages"]).lower()
        r.update({
            "pregunta_el_uso": bool(re.search(r"para qu[eé]|\busar|\buso\b", primera)),
            "sin_boton_kit": not any(c.get("kit") for c in todas_cards),
            "alcalinas_para_la_tele": any("ALCALIN" in c["nombre"].upper() for c in todas_cards),
        })
    return r


USOS = []  # (modelo, usage) de cada llamada a la API


def _medir():
    real = agent._una_llamada

    async def medida(messages, store, modelo=None):
        async for paso in real(messages, store, modelo):
            if not isinstance(paso, str):
                USOS.append((modelo, paso.usage))
            yield paso

    agent._una_llamada = medida

    # "modelo@effort" (p. ej. claude-sonnet-5@low): el effort solo existe aquí,
    # producción no lo usa. extra_body para no depender de la versión del SDK.
    real_kwargs = agent._stream_kwargs

    def con_effort(messages, store, modelo=None):
        base, _, effort = (modelo or agent.model).partition("@")
        kwargs = real_kwargs(messages, store, base)
        if effort:
            kwargs["extra_body"] = {"output_config": {"effort": effort}}
        return kwargs

    agent._stream_kwargs = con_effort


async def conversar(modelo, escenario, store):
    historial, turnos, segundos = [], [], []
    for texto in ESCENARIOS[escenario]:
        t0 = time.monotonic()
        final = None
        async for paso in agent.responder_stream(historial, texto, store, modelo=modelo):
            if not isinstance(paso, str):
                final = paso
        segundos.append(time.monotonic() - t0)
        historial = final["historial"]
        turnos.append({"cliente": texto,
                       **{k: final[k] for k in ("messages", "cards", "suggestions", "pasos")}})
    return {"modelo": modelo, "escenario": escenario, "turnos": turnos,
            "segundos": segundos, "checks": revisar(escenario, turnos)}


def costo(modelo):
    ent, sal = PRECIOS[modelo.partition("@")[0]]
    total = cache_leido = entrada = 0
    for m, u in USOS:
        if m != modelo:
            continue
        leido = u.cache_read_input_tokens or 0
        escrito = u.cache_creation_input_tokens or 0
        busquedas = getattr(u.server_tool_use, "web_search_requests", 0) if u.server_tool_use else 0
        total += (u.input_tokens * ent + escrito * ent * 1.25 + leido * ent * 0.1
                  + u.output_tokens * sal) / 1e6 + busquedas * WEB_SEARCH_USD
        cache_leido += leido
        entrada += u.input_tokens + escrito + leido
    return total, (cache_leido / entrada if entrada else 0)


def reporte(resultados, n):
    lineas = ["# Comparación de modelos\n"]
    for r in resultados:
        lineas.append(f"\n## {r['modelo']} — {r['escenario']}\n")
        for t, s in zip(r["turnos"], r["segundos"]):
            lineas.append(f"**Cliente:** {t['cliente']}  \n_({s:.1f} s)_\n")
            for m in t["messages"]:
                lineas.append(f"> {m}\n".replace("\n", "\n> ").rstrip("> ") + "\n")
            if t.get("pasos"):
                lineas.append("**Pasos:**\n")
                for i, p in enumerate(t["pasos"], 1):
                    lineas.append(f"{i}. {p}\n")
            for c in t["cards"]:
                extra = f" ×{c['cantidad_sugerida']}" if c.get("cantidad_sugerida") else ""
                etiqueta = f" [paso {c['paso']}]" if c.get("paso") is not None else ""
                lineas.append(f"- 🃏 **{c['nombre']}**{extra}{etiqueta} — {c.get('texto')}\n")
            if t["suggestions"]:
                lineas.append(f"- chips: {' · '.join(t['suggestions'])}\n")
        fallas = [k for k, v in r["checks"].items() if not v]
        lineas.append(f"\n**Falló:** {', '.join(fallas) or 'nada'}\n")
    Path("eval_resultados.md").write_text("".join(lineas), encoding="utf-8")

    print(f"\n{'check':30}" + "".join(f"{m:>20}" for m in MODELOS_CORRIDOS))
    checks = sorted({k for r in resultados for k in r["checks"]})
    for k in checks:
        fila = f"{k:30}"
        for m in MODELOS_CORRIDOS:
            vals = [r["checks"][k] for r in resultados if r["modelo"] == m and k in r["checks"]]
            fila += f"{f'{sum(vals)}/{len(vals)}':>20}"
        print(fila)
    print()
    for m in MODELOS_CORRIDOS:
        usd, ratio_cache = costo(m)
        segs = [s for r in resultados if r["modelo"] == m for s in r["segundos"]]
        convs = len([r for r in resultados if r["modelo"] == m])
        print(f"{m:20} ${usd / convs:.3f} por conversación · {sum(segs) / len(segs):.1f} s por turno "
              f"(máx {max(segs):.1f}) · {ratio_cache:.0%} de la entrada salió del caché")
    print("\nConversaciones completas en eval_resultados.md")


async def main(n, modelos):
    _medir()
    store = _store()
    tareas = [conversar(m, e, store) for m in modelos for e in ESCENARIOS for _ in range(n)]
    resultados = await asyncio.gather(*tareas)
    reporte(resultados, n)


if __name__ == "__main__":
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    MODELOS_CORRIDOS = sys.argv[2:] or MODELOS
    asyncio.run(main(N, MODELOS_CORRIDOS))
