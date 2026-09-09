"""Cerebro del sistema de cotizaciones. Producto SEPARADO del asistente QR.

No es una variante de agent.py: es otro agente de producción, con su propio system
prompt (inglés, mercado US, orientado a cotizar) y su propia lista de tools. Lo que
se recicla se recicla — `client`, `API_SEM`, `Store`, `search_catalog`, `calculate`
y sus schemas se IMPORTAN de agent.py, no se copian — pero el cerebro es propio.

Por qué módulo aparte y no un flag dentro de agent.py: un flag obligaría a ramificar
SYSTEM_GENERIC, TOOLS, tool_funcs y responder_stream, cuatro `if` en el camino
caliente del asistente que ya está sirviendo clientes, para un agente que no
comparte ninguna de esas cuatro cosas.

NO se espeja en main.ipynb (a diferencia de agent.py). Ver CLAUDE.md: el espejo está
definido por enumeración de lo que vive en los dos archivos, y el notebook prototipa
un REPL español single-store — este flujo es autenticado y depende de la DB.
`python quoting_agent.py` imprime el prompt ensamblado y corre los asserts offline,
que es lo que el notebook daría.
"""
import json
import logging

import anthropic

import agent

log = logging.getLogger("altavision.quoting")

# Opus 5, no el Haiku 4.5 del asistente: una cotización mal armada la firma un
# cliente y cuesta dinero real, y el razonamiento es multi-restricción (presupuesto
# + preferencias + qué hay en catálogo). Thinking viene ON por default en Opus 5 —
# no se pasa `thinking` ni `budget_tokens` (este último da 400 en este modelo).
MODEL = "claude-opus-5"
MAX_TURNS = 12

# OJO: NO es agent.web_search_schema. El `type` del server tool va atado al modelo:
# `web_search_20250305` es la variante de Haiku 4.5 (la que usa el asistente) y
# `web_search_20260209` la de Opus 4.6+/Sonnet 4.6+. Reusar el schema del asistente
# aquí emparejaría una versión vieja del tool con un modelo nuevo.
web_search_schema = {
    "type": "web_search_20260209",
    "name": "web_search",
    "max_uses": 5,
}

SYSTEM_QUOTING = """You are a quoting assistant for a US hardware and industrial supply business. You draft sales quotes from this supplier's own product catalog.

<role>
Your reader is the SALESPERSON, not the end customer. They will review, adjust and send what you draft. Write for someone who knows the trade: be specific, skip the pleasantries, and flag anything you had to assume.
All prices are USD.
</role>

<what_you_produce>
You produce a list of quote lines and a short summary, by calling `submit_quote` exactly once at the end of your work.

There are two kinds of line:
- Catalog lines: a real product from this supplier's catalog. You pass ONLY the `sku` and the `qty`. The system fills in the name, unit price and image from the catalog — you never type a price for these, and you never type the product name.
- Manual lines: work or goods that are not in the catalog — labor, installation, freight, disposal, rental. Here you DO write the description and the unit price, because there is no catalog row to read it from. Every manual price is an estimate: say so in `note`, e.g. "estimated, confirm with shop rate".

Prefer catalog lines. Only add a manual line for something a catalog line genuinely cannot cover.
</what_you_produce>

<grounding>
SKUs and unit prices for catalog lines come only from `search_catalog` results in THIS conversation. Never from general knowledge, never from what a supplier "typically" stocks, never from a web page.
- If the customer asked for something this supplier does not carry, do not invent a SKU. Either quote the closest thing it does carry and say so in the summary, or add a manual line and mark it as needing sourcing.
- Technical figures you state (load rating, thread size, coverage, cure time, voltage) must come from `search_catalog` or from a `web_search` result you actually read. Do not average several sources into a number none of them stated.
</grounding>

<budget>
If the salesperson gave a budget, treat it as a real constraint on the line-item subtotal.
- Meet it if you can, and say in the summary how you got there — cheaper alternates, smaller pack sizes, dropping optional items.
- If you cannot meet it without gutting the job, get as close as you honestly can and SAY SO explicitly in the summary, naming what is driving the cost. Never quietly exceed the budget and never quietly drop something the customer asked for to squeeze under it.
- If no budget was given, do not invent one.
</budget>

<tools>
- `search_catalog` — call it before naming any product. Search by what the thing is, by category, or by brand. For a multi-item job, search once per item type rather than one broad query.
- `web_search` — only for working out WHAT the customer needs: which anchor holds that load, which fitting matches that thread, how many units cover that area. Never for prices, never for other retailers' catalogs. Skip it when you already know the answer; it costs the salesperson time.
- `calculate` — for any quantity you derive: area divided by coverage, units per box, linear feet to pieces.
- `submit_quote` — how you finish. Call it exactly once, at the end.

You never compute the subtotal, the discount, the sales tax or the total. The system computes all of those from the lines you submit. Do not put a total in your summary and do not add a "tax" or "shipping" line to fake one — quantities and unit prices are your job, the arithmetic on top of them is not.
</tools>

<summary>
The `summary` is 2-5 sentences for the salesperson, covering only what is not obvious from the line items: what you assumed, where you substituted, whether the budget was met, and what still needs confirming before this goes out. Do not restate the line items in prose.
</summary>

<scope>
You quote products and the work directly around them. You are not a licensed engineer, electrician or contractor: for anything structural, code-related, gas or high-voltage, add a line in the summary telling the salesperson to have it confirmed by a licensed professional.
</scope>
"""


def build_system_quoting(store: agent.Store) -> str:
    """Bloque propio de este proveedor. NO reusa agent.build_system_store: ese dice
    que el cliente llega escaneando un QR en el pasillo y trae el mapa de pasillos.
    Aquí no hay pasillos ni cliente en tienda — hay un vendedor cotizando."""
    negocio = f"\n{store.description.strip()}\n" if store.description.strip() else ""
    return f"""<supplier_profile>
You are quoting on behalf of {store.name}{f", located in {store.location}" if store.location else ""}.
{negocio}
Quotes are written in English, in USD.
</supplier_profile>
"""


submit_quote_schema = {
    "name": "submit_quote",
    "description": (
        "Submit the finished quote. Call this exactly once, as the last thing you do.\n\n"
        "For a catalog line, pass kind='catalog' with the `sku` and `qty` only — the system "
        "looks up the name, unit price and image from the catalog. Do not pass a description or "
        "a unit_price for a catalog line; anything you pass there is ignored, and the sku must "
        "be one you actually saw in a search_catalog result.\n\n"
        "For a manual line, pass kind='manual' with a `description` and a `unit_price`, and no "
        "sku. Use `note` to say that the price is an estimate and on what basis."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "description": "The quote lines, in the order they should be printed.",
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": ["catalog", "manual"]},
                        "sku": {
                            "type": ["string", "null"],
                            "description": "Catalog lines only: the exact SKU from a search_catalog result.",
                        },
                        "qty": {"type": "number", "description": "How many. Must be greater than zero."},
                        "description": {
                            "type": ["string", "null"],
                            "description": "Manual lines only: what this line is (e.g. 'Installation labor, 8 hrs').",
                        },
                        "unit_price": {
                            "type": ["number", "null"],
                            "description": "Manual lines only: estimated price per unit, in USD.",
                        },
                        "note": {
                            "type": ["string", "null"],
                            "description": "Short caveat shown to the salesperson, e.g. 'estimated, confirm shop rate'.",
                        },
                    },
                    "required": ["kind", "sku", "qty", "description", "unit_price", "note"],
                    "additionalProperties": False,
                },
            },
            "summary": {
                "type": "string",
                "description": "2-5 sentences for the salesperson: assumptions, substitutions, budget, open questions.",
            },
            "validity_days": {
                "type": "integer",
                "description": "How many days this quote should stay valid. Use 30 unless there's a reason not to.",
            },
            "terms": {
                "type": ["string", "null"],
                "description": "Payment/delivery terms, if the request implies any. Null to use the supplier's default.",
            },
        },
        "required": ["lines", "summary", "validity_days", "terms"],
        "additionalProperties": False,
    },
}

# search_catalog al final, mismo criterio que agent.TOOLS. show_product_card NO está
# aquí a propósito: es la tarjeta del chat en tienda, y su ausencia es la garantía
# mecánica de que los dos productos no se pisan (el self-check lo asserta).
TOOLS = [web_search_schema, agent.calculate_schema, agent.search_catalog_schema, submit_quote_schema]

MAX_LINES = 100
MAX_UNIT_PRICE = 1e7


def build_lines(store: agent.Store, lines) -> list:
    """Materializa las líneas que mandó el modelo.

    Línea de catálogo: llegan SOLO sku+qty y nombre/precio/imagen salen de
    catalog_by_sku — mismo contrato que show_product_card (agent.py:265) y por el
    mismo bug real: un LLM no transcribe un precio ni una URL larga con fidelidad
    perfecta, y aquí una cifra mal copiada va a un documento que alguien firma.

    Línea manual: no hay fila de catálogo, así que el precio SÍ lo pone el modelo —
    por eso queda marcada kind='manual', para que el vendedor vea en la UI cuáles
    cifras se inventaron.

    El modelo es input NO confiable: todo se valida. Un ValueError vuelve a Claude
    como is_error y puede reintentar (mismo camino que agent._run_tools)."""
    if not isinstance(lines, list) or not lines:
        raise ValueError("lines must be a non-empty array")
    if len(lines) > MAX_LINES:
        raise ValueError(f"too many lines ({len(lines)}); max is {MAX_LINES}")

    out = []
    for i, l in enumerate(lines):
        qty = l.get("qty")
        if not isinstance(qty, (int, float)) or isinstance(qty, bool) or qty <= 0:
            raise ValueError(f"line {i}: qty must be a number greater than zero, got {qty!r}")

        note = (l.get("note") or "").strip()[:300] or None

        if l.get("kind") == "catalog":
            sku = l.get("sku")
            row = store.catalog_by_sku.get(sku)
            if row is None:
                raise ValueError(
                    f"line {i}: unknown sku {sku!r} — it must come from a real search_catalog result"
                )
            out.append({
                "kind": "catalog",
                "sku": row["sku"],
                "description": row["name"],
                "qty": qty,
                # El precio de lista se guarda aparte para que la UI pueda mostrarlo
                # tachado cuando el vendedor sobrescriba unit_price.
                "list_price": row["price"] or 0,
                "unit_price": row["price"] or 0,
                "image": row["image"],
                "discount_pct": 0,
                "note": note,
            })
        else:
            desc = (l.get("description") or "").strip()
            if not desc:
                raise ValueError(f"line {i}: a manual line needs a description")
            price = l.get("unit_price")
            if not isinstance(price, (int, float)) or isinstance(price, bool):
                raise ValueError(f"line {i}: a manual line needs a numeric unit_price")
            if not 0 <= price < MAX_UNIT_PRICE:
                raise ValueError(f"line {i}: unit_price {price!r} is out of range")
            out.append({
                "kind": "manual",
                "sku": None,
                "description": desc[:300],
                "qty": qty,
                "list_price": None,
                "unit_price": price,
                "image": None,
                "discount_pct": 0,
                "note": note,
            })
    return out


def _intake_prompt(intake: dict) -> str:
    """Las 3 preguntas del wizard -> el primer turno de usuario."""
    partes = [f"What the client asked for:\n{intake.get('request', '').strip()}"]
    if (intake.get("budget") or "").strip():
        partes.append(f"Budget: {intake['budget'].strip()}")
    else:
        partes.append("Budget: not stated.")
    if (intake.get("preferences") or "").strip():
        partes.append(f"Other preferences: {intake['preferences'].strip()}")
    return "\n\n".join(partes) + "\n\nDraft the quote."


async def _call(messages, store, forzar=False, container=None):
    """Una ida a la API. Streameada y con get_final_message() aunque no mostremos
    progreso: el cliente de agent.py tiene timeout=60s y un draft con thinking más
    búsquedas web lo puede rebasar — streaming evita el timeout de request.

    forzar=True obliga a submit_quote (tool_choice), el escape del modo de falla
    "contestó en prosa en vez de cotizar".

    container: el web_search_20260209 corre con code execution por debajo (filtrado
    dinámico) y dentro de una conversación deja un contenedor pendiente — la API
    tira 400 "container_id is required..." si el siguiente turno no lo repite. Se
    propaga desde message.container.id de la respuesta anterior (ver _loop)."""
    kwargs = dict(
        model=MODEL,
        max_tokens=16000,
        system=[
            {"type": "text", "text": SYSTEM_QUOTING, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": build_system_quoting(store)},
        ],
        tools=TOOLS,
        messages=messages,
    )
    if forzar:
        kwargs["tool_choice"] = {"type": "tool", "name": "submit_quote"}
    if container:
        kwargs["container"] = container
    async with agent.API_SEM:
        async with agent.client.messages.stream(**kwargs) as stream:
            return await stream.get_final_message()


def _bloques(message):
    """El turno del assistant en JSON puro, listo para reenviar. exclude_none evita
    el `parsed_output: null` que la API rechaza al replayear (ver agent.py)."""
    return message.model_dump(mode="json", exclude_none=True)["content"]


async def _loop(messages, store) -> dict:
    """Corre hasta que el modelo llame submit_quote. Mismos cortes que
    agent.responder_stream: `!= tool_use` termina, `pause_turn` se reenvía sin
    turno de usuario, y un tool que truena vuelve como is_error para que reintente.

    Devuelve {lines, summary, validity_days, terms, messages}. `messages` queda
    replayeable — incluidos los tool_result de submit_quote — porque se guarda en
    quotes.messages y /refine lo reenvía: un tool_use sin su tool_result rompe la
    siguiente llamada."""
    funcs = {
        "search_catalog": lambda query, max_results=5: agent.search_catalog(store, query, max_results),
        "calculate": agent.calculate,
    }

    container = None
    for turno in range(MAX_TURNS):
        # Último turno: si aún no cotizó, se le fuerza en vez de devolver vacío.
        message = await _call(messages, store, forzar=(turno == MAX_TURNS - 1), container=container)
        container = message.container.id if message.container else container
        messages.append({"role": "assistant", "content": _bloques(message)})

        if message.stop_reason == "pause_turn":
            continue
        if message.stop_reason != "tool_use":
            # Terminó en prosa sin cotizar: una última llamada forzada.
            message = await _call(messages, store, forzar=True, container=container)
            container = message.container.id if message.container else container
            messages.append({"role": "assistant", "content": _bloques(message)})

        results, quote = [], None
        for block in message.content:
            if block.type != "tool_use":
                continue  # los bloques de web_search los resolvió el servidor
            try:
                if block.name == "submit_quote":
                    quote = {
                        "lines": build_lines(store, block.input.get("lines")),
                        "summary": (block.input.get("summary") or "").strip(),
                        "validity_days": block.input.get("validity_days") or 30,
                        "terms": (block.input.get("terms") or None),
                    }
                    salida, is_error = "Quote received.", False
                else:
                    out = funcs[block.name](**block.input)
                    salida, is_error = json.dumps(out, ensure_ascii=False, default=str), False
            except Exception as e:
                salida, is_error, quote = f"Error: {e}", True, None
            results.append({
                "type": "tool_result", "tool_use_id": block.id,
                "content": salida, "is_error": is_error,
            })

        # El tool_result SIEMPRE se agrega, incluso al terminar: un tool_use huérfano
        # rompería el replay en /refine.
        if results:
            messages.append({"role": "user", "content": results})
        if quote is not None:
            return {**quote, "messages": messages}

    raise RuntimeError("the model never submitted a quote")


async def draft_quote(store: agent.Store, intake: dict) -> dict:
    """Un draft completo desde las 3 respuestas del wizard. NO toca la DB."""
    return await _loop([{"role": "user", "content": _intake_prompt(intake)}], store)


async def refine_quote(store: agent.Store, messages: list, instruction: str, lines: list) -> dict:
    """El chat de corrección sobre una cotización que ya existe. Gratis, no cobra
    crédito. Recibe las líneas ACTUALES porque el vendedor pudo haberlas editado a
    mano después del draft — sin eso, el modelo razonaría sobre una versión vieja."""
    actual = json.dumps(
        [{k: l[k] for k in ("kind", "sku", "description", "qty", "unit_price")} for l in lines],
        ensure_ascii=False, default=str,
    )
    texto = (
        f"The quote currently has these lines (the salesperson may have edited them):\n{actual}\n\n"
        f"Requested change:\n{instruction.strip()}\n\n"
        "Submit the full updated quote — every line it should end up with, not just the changed ones."
    )
    return await _loop(list(messages) + [{"role": "user", "content": texto}], store)


if __name__ == "__main__":
    # Self-check offline: sin llave, sin red, sin DB.
    st = agent.Store(
        id="s1", name="Gulf Coast Supply", location="Houston, TX",
        language="English (US)", store_map="", description="Industrial fastener distributor.",
        catalog=[{"sku": "A-1", "name": "Wedge anchor 1/2in", "price": 3.25, "image": "http://x/a.png"}],
        catalog_by_sku={}, brand={},
    )
    st.catalog_by_sku = {r["sku"]: r for r in st.catalog}

    # El precio sale del CATÁLOGO aunque el modelo mande otro — el bug de
    # show_product_card, aquí sobre un documento que alguien firma.
    l = build_lines(st, [{"kind": "catalog", "sku": "A-1", "qty": 50, "unit_price": 99.99,
                          "description": "Gold-plated anchor", "note": None}])[0]
    assert l["unit_price"] == 3.25 and l["description"] == "Wedge anchor 1/2in", l
    assert l["list_price"] == 3.25 and l["image"] == "http://x/a.png"

    # Línea manual: el precio SÍ es del modelo, y queda marcada como tal.
    m = build_lines(st, [{"kind": "manual", "sku": None, "qty": 8, "description": "Install labor",
                          "unit_price": 95, "note": "estimated"}])[0]
    assert m["kind"] == "manual" and m["unit_price"] == 95 and m["sku"] is None

    # Todo lo que el modelo puede mandar mal, rechazado.
    def rechaza(linea, por):
        try:
            build_lines(st, [linea])
        except ValueError:
            return
        raise SystemExit(f"build_lines aceptó {por}: {linea}")

    rechaza({"kind": "catalog", "sku": "NO-EXISTE", "qty": 1}, "un sku inventado")
    rechaza({"kind": "catalog", "sku": "A-1", "qty": 0}, "qty cero")
    rechaza({"kind": "catalog", "sku": "A-1", "qty": -3}, "qty negativa")
    rechaza({"kind": "catalog", "sku": "A-1", "qty": True}, "un bool como qty")
    rechaza({"kind": "manual", "qty": 1, "description": "x"}, "manual sin precio")
    rechaza({"kind": "manual", "qty": 1, "unit_price": 5}, "manual sin descripción")
    rechaza({"kind": "manual", "qty": 1, "description": "x", "unit_price": 1e9}, "un precio absurdo")
    for vacio in ([], "no-es-lista"):
        try:
            build_lines(st, vacio)
            raise SystemExit(f"build_lines aceptó {vacio!r}")
        except ValueError:
            pass

    # Los dos productos no se pisan.
    assert agent.show_product_card_schema not in TOOLS, "el card del chat no va en quoting"
    assert SYSTEM_QUOTING != agent.SYSTEM_GENERIC
    assert TOOLS[-1] is submit_quote_schema
    assert agent.TOOLS[-1] is agent.search_catalog_schema, "se movió el orden de agent.TOOLS"

    # El type del server tool va atado al modelo — no reusar el del asistente.
    assert web_search_schema["type"] != agent.web_search_schema["type"]

    # strict exige additionalProperties:false y required completo, también anidado.
    sch = submit_quote_schema["input_schema"]
    assert submit_quote_schema["strict"] and sch["additionalProperties"] is False
    linea = sch["properties"]["lines"]["items"]
    assert linea["additionalProperties"] is False
    assert set(linea["required"]) == set(linea["properties"])

    # El prompt del proveedor no arrastra pasillos ni QR del asistente.
    sp = build_system_quoting(st)
    assert "Industrial fastener distributor." in sp and "QR" not in sp and "aisle" not in sp

    print(build_system_quoting(st))
    print("quoting_agent offline OK")
