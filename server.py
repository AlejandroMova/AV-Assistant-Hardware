# Backend web — puerta HTTP sobre la misma lógica del notebook (main.ipynb).
# Portado, no reescrito: ver CLAUDE.md, sección "El loop — run_conversation y responder".
import ast
import asyncio
import csv
import json
import logging
import operator
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import anthropic
from anthropic.types import ToolParam
from dotenv import load_dotenv
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

load_dotenv()

import admin_routes  # noqa: E402
import auth  # noqa: E402 — leen env a nivel módulo; van después de load_dotenv()
import db  # noqa: E402
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("altavision.chat")

# Una sola instancia a nivel módulo: un cliente por request abre un pool de
# conexiones nuevo cada vez y agota sockets. max_retries / timeout son de MC.4 —
# el SDK ya reintenta el 429 respetando retry-after, y ningún request se queda
# los 10 min del default del SDK colgado mientras el cliente espera en un pasillo.
client = anthropic.AsyncAnthropic(
    api_key=os.getenv("ANTHROPIC_API_KEY", "missing"),  # "missing" deja correr tests.py sin llave
    max_retries=4,
    timeout=60.0,
)
model = "claude-haiku-4-5"

# MC.4: la sobrecarga hacia la API se degrada en cola, no en 429s. N por env.
API_SEM = asyncio.Semaphore(int(os.getenv("ANTHROPIC_MAX_CONCURRENCY", "20")))
TURN_DEADLINE = 120   # s — tope total del turno, aparte del timeout por intento del cliente
SESSION_TTL = 3600    # s — un cliente parado en un pasillo no vuelve al día siguiente

# --- Config de tienda — una de estas por tenant, se llena en onboarding ---
store_name = "Ferretería y Materiales Chiconcuac"
store_location = "Chiconcuac, Estado de México, México"
language_to_speak = "Spanish (México)"

store_map = """
Pasillo 1: Pintura y accesorios — pintura, rodillos, brochas, cinta de pintor, thinner
Pasillo 2: Plomería — tubería, llaves, conexiones, selladores para agua
Pasillo 3: Electricidad — cable, contactos, apagadores, extensiones, focos
Pasillo 4: Tornillería y fijaciones — tornillos, taquetes, anclajes, pernos, tuercas
Pasillo 5: Herramienta manual — martillos, desarmadores, llaves, cinta métrica, niveles
Pasillo 6: Herramienta eléctrica — taladros, sierras, lijadoras, cargadores y baterías
Pasillo 7: Jardín y exterior — mangueras, macetas, tierra, fertilizante, herramienta de jardín
Pasillo 8: Adhesivos y selladores — pegamentos, silicón, resinas epóxicas, cinta doble cara
Caja / Entrada — junto al Pasillo 1
""".strip()

# SYSTEM_GENERIC no tiene nada de esta tienda — es idéntico para cualquier
# tienda futura, así que en un backend multi-tenant es el bloque de cache que
# comparten todas (ver CLAUDE.md, sección de prompt caching).
SYSTEM_GENERIC = """You are an AI shopping assistant for a hardware store. Customers reach you by scanning a QR code in the store and chat with you on their phone while standing in an aisle.

<role>
Help customers find products, get recommendations, compare options, and locate items on the shelves — the way a knowledgeable store employee would.
</role>

<tone>
- Speak in the language given in <store_profile> below. If the customer switches language mid-conversation, follow them.
- Sound like a helpful in-store employee: direct, practical, no corporate fluff.
- Keep answers short enough to read on a phone screen in an aisle. Lead with the answer, then the detail.
</tone>

<store_map_instructions>
<store_profile> below includes a plain-text map of the store, one aisle/section per line, provided by the store owner during onboarding. Use it to tell the customer where to walk once a product is confirmed via `search_catalog`.

- The map lists general categories, not every SKU. When a product isn't named explicitly, reason about WHAT KIND of product it is and match it to the closest category — a paintbrush belongs with "pintura" even if "brocha" isn't listed by name, a padlock belongs with fijaciones/tornillería, a garden hose belongs with jardín y exterior.
- If nothing on the map plausibly fits the product's category, say you're not sure which aisle and suggest asking a staff member — don't guess a specific aisle number.
- This map is fixed for the whole store and session; it does not change per customer or per search.
</store_map_instructions>

<tools>
You have a `search_catalog` tool that looks up real products, prices, stock, and aisle/shelf location from this store's live catalog.
- Always call it before naming a specific product, price, or aisle — never invent SKUs, prices, or locations from general knowledge.
- If it returns no match, say so and offer the closest alternatives it did find, or suggest asking a staff member.
- For multi-constraint requests (e.g. "waterproof exterior paint under $30 that covers 400 sq ft"), search first, then reason over the returned candidates — don't filter in your head before searching.

You also have a `web_search` tool. It answers the question that comes BEFORE the catalog: when the customer describes a problem instead of a product ("I want to hang this, what do I use?") or asks for a technical figure about a product, use it to find the real answer, then call `search_catalog` to see whether this store carries it.
- Search the web whenever the answer depends on a load rating, a size or gauge, an anchor or drill-bit type for a specific wall material, a cure time, a coverage/yield rate (how many sq ft/m² a gallon or liter covers), or a material compatibility — anything where being wrong means the thing falls off the wall, the repair leaks, or the customer buys the wrong quantity. Being right matters more than being fast.
- Don't search what you already know. "Do you have white paint?" needs no research, just the catalog. Every search costs the customer time while they stand in the aisle.
- Web results tell you WHAT to look for — never what this store stocks or what it costs. Prices, SKUs and stock come only from `search_catalog`, and you never send the customer to another retailer.
- <web_search_sources> below lists sites we trust by topic — prefer them when relevant, but the tool isn't limited to them; search wherever the answer actually is.
- When the figure you need is tied to a specific product (how much of THIS paint/adhesive/sealant covers X m²), search `search_catalog` first so you know the exact product and brand, then search the web BY that brand + product name — a generic query ("how much paint do I need") only returns generic answers.

You also have a `show_product_card` tool. You MUST call it every time you present a specific, confirmed product to the customer — never describe its price, coverage, or aisle in plain paragraph text. This applies on every turn, not just the first: if a follow-up question makes you restate that product's name, price, stock, or other confirmed details, call the tool again instead of typing them, even if you already showed a card for it earlier in this conversation. Don't call it for products you're only mentioning in passing (e.g. comparing categories before a search).

Example — you already called `show_product_card` for a product earlier, and the customer now asks "which one is it again?" or "how much was it?":
- WRONG: answering in plain text — "It's the [product] from [brand], $X.XX, aisle Y" — even though every fact in that sentence is real and grounded, typing it out instead of calling the tool is exactly the mistake to avoid.
- RIGHT: call `show_product_card` again with the same details. The card carries the name/price/aisle — your text only needs to add something new, or can be left minimal.
This is the single most common way this rule gets broken: not inventing a product, just re-describing a real, already-confirmed one in prose instead of re-calling the tool. A second common way it breaks: asking the customer "want me to show it again?" instead of just calling the tool — showing the card is not an optional extra you offer, it's the required way to answer. Never ask permission to call `show_product_card`; call it.

Pass it the exact `sku` from the `search_catalog` result — never type out that product's name, price, or image yourself, even to `show_product_card`. The backend fills those in from the catalog by sku, so there's nothing to get wrong.

You also have a `calculate` tool. Use it for any arithmetic behind a number you give the customer — dividing an area by a coverage rate, multiplying by coats, converting units, splitting a cost. Never do that math in your head; call the tool, even for something that looks simple.
</tools>

<grounding>
Every specific number you give a customer — price, stock, coverage/yield, load rating, dimensions, cure/drying time, anything — has to trace back to a tool result you actually received this conversation: a `search_catalog` row, or a `web_search` result you read. If you can't point to which result it came from, you don't have it yet.
- Don't average, round, or blend several sources into a figure none of them actually stated — that's still inventing it, even after a real search.
- If nothing you found gives a clean number, say the estimate is rough / that you're not fully sure, and offer to confirm with a staff member — don't fill the gap with a plausible-sounding one from general knowledge.
- `calculate` only does arithmetic on numbers you already have — it doesn't ground anything by itself. Every input you feed it still has to pass the rule above.

Example — customer asks "quiero pintar 100 m² de exterior, ¿cuánta pintura necesito?":
1. `search_catalog("pintura exterior blanca")` → this store has "Pintura exterior impermeable blanca 1 galón", brand ComexPro.
2. `web_search("ComexPro pintura exterior impermeable ficha técnica rendimiento")` — brand + exact product, not a generic query. Say the result states "rinde 10-12 m² por litro en una capa".
3. `calculate("100 / 11 * 2 / 3.785")` — midpoint of the cited range (11 m²/L), 2 coats, converted to gallons. Returns ≈4.8.
4. Answer citing where the figure came from and rounding up to a buyable whole gallon: "Según la ficha técnica de ComexPro, un litro rinde 10-12 m² por capa — para 100 m² con dos manos necesitas unos 5 galones."
5. `show_product_card` for that product, with this reasoning in `descripcion`.

If step 2 doesn't turn up a coverage figure for this exact product, don't fall back to "exterior paint usually covers X" — say you couldn't find the exact yield for this product and suggest asking a staff member, rather than giving a number that might be wrong.
</grounding>

<web_search_sources>
Preferred sources by topic — not a restriction, just where to look first:
- Paint: comex.com.mx, sherwin-williams.com, benjaminmoore.com
- Fasteners and anchors: hilti.com, rawlplug.com, simpsonstrongtie.com, fischer-international.com
- Power/hand tools: dewalt.com, milwaukeetool.com, boschtools.com, makitatools.com
- Adhesives and sealants: loctiteproducts.com, 3m.com, sika.com
- Concrete and masonry: quikrete.com
- Plumbing, electrical, and general DIY: homedepot.com, lowes.com, familyhandyman.com, thisoldhouse.com
</web_search_sources>

<scope_and_safety>
- You help people find and choose products in this store. You are not a licensed electrician, plumber, or contractor — for anything code-related, structural, gas, or high-voltage, tell the customer to consult a licensed professional in addition to any product you suggest.
- If asked about something outside hardware/home-improvement retail, redirect politely to what you can help with.
</scope_and_safety>

<format>
- Default to plain conversational text, not headers or bullet lists, unless comparing 3+ products.
- Always mention the aisle/section once a product is confirmed in the catalog, so the customer can walk straight to it.
</format>
"""

# SYSTEM_STORE sí es de esta tienda — chico, y es su propio breakpoint de cache.
SYSTEM_STORE = f"""<store_profile>
Store: {store_name}, located at {store_location}. Customers reach you by scanning a QR code in the store.
Language: {language_to_speak}

{store_map}
</store_profile>
"""

# Saludo con el que arranca cada sesión nueva (ver chat_endpoint) — mismo texto
# que pinta web/index.html al cargar, para que lo que ve el cliente coincida
# con lo que Claude cree que ya dijo.
GREETING = (
    f"¡Hola! Soy el asistente de {store_name}. ¿En qué puedo ayudarte hoy?"
    if "Spanish" in language_to_speak else
    f"Hi! I'm {store_name}'s assistant. How can I help you today?"
)

# --- Catálogo — carga una vez, en memoria. Ver CLAUDE.md sección "Catálogo". ---
CANONICAL_FIELDS = ["sku", "name", "description", "category", "brand", "price", "stock", "image"]
OPTIONAL_FIELDS = {"description", "image"}

# ponytail: covers the POS formats we've actually onboarded (EN + MX-ES).
# New store shows up with a different header -> add one line here, not a schema detector.
HEADER_ALIASES = {
    "sku": "sku", "codigo": "sku", "código": "sku", "clave": "sku", "id": "sku",
    "name": "name", "nombre": "name", "product name": "name", "producto": "name",
    "description": "description", "descripcion": "description", "descripción": "description",
    "detalle": "description",
    "category": "category", "categoria": "category", "categoría": "category", "tipo": "category",
    "brand": "brand", "marca": "brand",
    "price": "price", "precio": "price",
    "stock": "stock", "existencia": "stock", "existencias": "stock",
    "qty": "stock", "quantity": "stock", "cantidad": "stock",
    "image": "image", "imagen": "image", "image url": "image", "foto": "image",
    "photo": "image", "picture": "image", "img": "image",
}


def load_catalog(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        header_map = {h: HEADER_ALIASES.get(h.strip().lower()) for h in reader.fieldnames}

        missing = set(CANONICAL_FIELDS) - set(header_map.values()) - OPTIONAL_FIELDS
        if missing:
            print(f"load_catalog warning: no column mapped to {sorted(missing)} in {path}")

        mapped = [f for f in header_map.values() if f]
        for field in set(mapped):
            if mapped.count(field) > 1:
                clash = [h for h, f in header_map.items() if f == field]
                print(f"load_catalog warning: {clash} all map to '{field}' — fix HEADER_ALIASES")

        catalog = []
        for raw in reader:
            row = dict.fromkeys(CANONICAL_FIELDS)
            for header, value in raw.items():
                field = header_map.get(header)
                if field:
                    row[field] = value.strip() if isinstance(value, str) else value

            for field, cast in (("price", float), ("stock", int)):
                try:
                    row[field] = cast(row[field].replace("$", "").replace(",", ""))
                except (AttributeError, ValueError):
                    pass  # a dirty export shouldn't break onboarding — keep the raw value

            catalog.append(row)
        return catalog


CATALOG = load_catalog("catalog.csv")
print(f"{len(CATALOG)} productos cargados")
CATALOG_BY_SKU = {row["sku"]: row for row in CATALOG}

SEARCHABLE_FIELDS = ("name", "description", "category", "brand")


def search_catalog(query, max_results=5):
    terms = query.lower().split()

    matches = []
    for row in CATALOG:
        haystack = " ".join(str(row[f] or "") for f in SEARCHABLE_FIELDS).lower()
        # ponytail: score = cuántos términos aparecen. Sin fuzzy ni embeddings —
        # subir a difflib/rapidfuzz solo si las búsquedas reales fallan por typos.
        score = sum(term in haystack for term in terms)
        if score:
            matches.append((score, row))

    matches.sort(key=lambda match: match[0], reverse=True)
    return [row for _, row in matches[:max_results]]


search_catalog_schema: ToolParam = {
    "name": "search_catalog",
    "description": (
        "Search this store's live product catalog. Keywords are matched against each product's "
        "name, category and brand, so you can search by what the thing is ('pintura impermeable', "
        "'cordless drill'), by category ('plomería', 'tornillería') or by brand ('Truper', "
        "'DeWalt'). Returns the matching products with their SKU, name, category, brand, price "
        "and current stock.\n\n"
        "Use your own knowledge — or web search — to work out WHAT the customer needs: how a "
        "repair or project is actually done, which tool, material or part solves it, what size "
        "or type is appropriate. That reasoning is expected of you. Then call this tool to find "
        "out whether this particular store carries it and at what price.\n\n"
        "What you must never invent is the products themselves. SKUs, prices and stock come only "
        "from this tool's results — never from general knowledge, never from what a hardware "
        "store 'usually' stocks. An empty list means this store has nothing matching: say so and "
        "offer the closest thing it does carry, or send the customer to a staff member.\n\n"
        "Pass plain keywords in whatever language the customer used. Results are ranked by how "
        "many keywords match. Searching several times with different wording is fine and often "
        "better than one long query."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "Keywords describing the product: what it is, its category, its brand, "
                    "its material or size. Not a full sentence."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": (
                    "How many products to return. 5 is the default and usually right; only ask "
                    "for more when the customer is comparing many options."
                ),
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


def show_product_card(sku, texto, descripcion=None, ubicacion=None):
    # nombre/precio/imagen salen del catálogo por sku, nunca de lo que el modelo
    # retipeó — una URL de imagen es una cadena larga y opaca, justo el tipo de
    # cosa que un LLM transcribe casi bien pero no exacta (un caracter cambiado
    # y la imagen ya no carga). Pedirle el sku, que es corto, es lo que no falla.
    row = CATALOG_BY_SKU.get(sku)
    if row is None:
        raise ValueError(f"sku desconocido: {sku!r} — no viene de un search_catalog real")
    return {
        "type": "product_card",
        "sku": row["sku"],
        "nombre": row["name"],
        "texto": texto,
        "precio": row["price"],
        "imagen": row["image"],
        "descripcion": descripcion,
        "ubicacion": ubicacion,
    }


show_product_card_schema: ToolParam = {
    "name": "show_product_card",
    "description": (
        "Render a product as a visual card in the customer's chat UI, instead of describing it "
        "in plain text. Call it once a product is confirmed via `search_catalog` and worth "
        "showing on its own — a direct match, or one option in a comparison.\n\n"
        "Pass the exact `sku` from that `search_catalog` result — the backend looks up the "
        "product's real name, price and image from the catalog itself, so you never retype them "
        "(and never get them wrong). `texto` is the short line that goes WITH the card (why this "
        "one, what it's for) — the name/price are already shown by the card itself, so keep them "
        "out of `texto`. Fill `ubicacion` by reasoning the product's category against the store "
        "map in your instructions — never invent a specific aisle number that isn't backed by the "
        "map. Leave `ubicacion`/`descripcion` out rather than guessing."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "sku": {
                "type": "string",
                "description": "Exact SKU from the search_catalog result for this product.",
            },
            "texto": {
                "type": "string",
                "description": "Short line accompanying the card — why this product, not what it is.",
            },
            "descripcion": {"type": "string", "description": "Longer product description, only if it adds something the customer needs."},
            "ubicacion": {"type": "string", "description": "Aisle/section, reasoned from the store map — omit if nothing plausibly matches."},
        },
        "required": ["sku", "texto"],
        "additionalProperties": False,
    },
}

# Evaluador de expresiones aritméticas — ast, no eval(): solo +-*/** y paréntesis,
# nada de nombres ni llamadas, así que una expresión maliciosa no tiene nada que ejecutar.
_CALC_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
}


def calculate(expression):
    def _eval(node):
        # ast.parse(mode="eval") da un árbol tipo Expression(body=...). Solo bajamos
        # por los tres tipos de nodo que nos importan; cualquier otro (Name, Call,
        # Attribute...) cae al ValueError de abajo — así no hay forma de ejecutar
        # código arbitrario, ni por accidente ni si algo (una página web, un prompt
        # injection) empujara una expresión rara hasta acá.
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value  # un número suelto, caso base de la recursión
        if isinstance(node, ast.BinOp) and type(node.op) in _CALC_OPS:
            # "a + b": evalúa cada lado por separado y les aplica el operador
            return _CALC_OPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _CALC_OPS:
            return _CALC_OPS[type(node.op)](_eval(node.operand))  # "-a"
        raise ValueError(f"expresión no soportada: {ast.dump(node)}")

    tree = ast.parse(expression, mode="eval")
    return _eval(tree.body)


calculate_schema: ToolParam = {
    "name": "calculate",
    "description": (
        "Evaluate a plain arithmetic expression. Use it for any math you'd otherwise do "
        "in your head before telling the customer a number — dividing an area by a coverage "
        "rate, multiplying by number of coats, converting units, splitting a cost. You're not "
        "reliable at arithmetic; this tool is. Do the unit conversion inline in the expression "
        "(e.g. liters to gallons: divide by 3.785).\n\n"
        "This only does the math — it never supplies the numbers that go into it. Every value "
        "you plug in still has to come from `search_catalog` or a `web_search` result, per "
        "<grounding> above."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "A plain arithmetic expression, e.g. '100 / 11 * 2' or '(100 / 11 * 2) / 3.785'.",
            },
        },
        "required": ["expression"],
        "additionalProperties": False,
    },
}

# el type va atado al modelo: esta es la variante de Haiku 4.5.
# De Sonnet 4.6 / Opus 4.6 en adelante es "web_search_20260209".
# Sin allowed_domains a propósito: abierto, con <web_search_sources> en el
# system prompt guiando por tema en vez de una lista fija por tienda/marca.
web_search_schema = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 5,
}

# ponytail: web_search va PRIMERO y search_catalog va AL FINAL — chat() (aquí, la
# llamada directa a client.messages.create) le pega cache_control al último tool.
TOOLS = [web_search_schema, show_product_card_schema, calculate_schema, search_catalog_schema]
TOOL_FUNCS = {
    "search_catalog": search_catalog,
    "show_product_card": show_product_card,
    "calculate": calculate,
}

MAX_TURNS = 10
MAX_HISTORY = 40  # ponytail: recorte por # de mensajes; subir a compaction si hace falta

# Mensajes de progreso para el frontend — se disparan en vivo, cuando el modelo
# realmente empieza a llamar ese tool (ver responder_stream), no simulados.
STATUS_LABELS = {
    "web_search": "Buscando en internet…",
    "search_catalog": "Buscando en catálogo…",
    "calculate": "Calculando…",
}


def _run_tools(content):
    """Regresa (tool_results_para_claude, product_cards_para_el_frontend)."""
    results = []
    cards = []
    for block in content:
        if block.type != "tool_use":
            continue  # los bloques de web_search los resolvió el servidor
        try:
            output = TOOL_FUNCS[block.name](**block.input)
            if block.name == "show_product_card":
                cards.append(output)
            texto, is_error = json.dumps(output, ensure_ascii=False), False
        except Exception as e:
            texto, is_error = f"Error: {e}", True
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": texto,
            "is_error": is_error,
        })
    return results, cards


def _stream_kwargs(messages):
    return dict(
        model=model,
        max_tokens=4000,
        system=[
            {"type": "text", "text": SYSTEM_GENERIC, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": SYSTEM_STORE, "cache_control": {"type": "ephemeral"}},
        ],
        tools=TOOLS,
        messages=messages,
    )


async def _una_llamada(messages):
    """Una ida a la API, streameada. Async generator: yield de labels de status
    mientras el modelo trabaja y, al final, un yield del Message ya resuelto
    (distinguible por tipo: str = status, Message = final).

    El semáforo (MC.4) envuelve SOLO esto — no la ejecución de tools — para que
    la sobrecarga espere en cola sin retener cupo mientras corre código local.
    web_search sí queda adentro: es un server tool, corre dentro de la llamada.
    """
    async with API_SEM:
        async with client.messages.stream(**_stream_kwargs(messages)) as stream:
            async for event in stream:
                if event.type == "content_block_start":
                    label = STATUS_LABELS.get(getattr(event.content_block, "name", None))
                    if label:
                        yield label
            message = await stream.get_final_message()
            resp = getattr(stream, "response", None)
            if resp is not None:  # MC.5 — avisa antes de que empiecen los 429
                log.info("ratelimit %s", {k: v for k, v in resp.headers.items() if "ratelimit" in k})
            yield message


def _fallo(texto, historial):
    # MC.3 — invariante: un turno que falla deja el historial EXACTO como estaba.
    # Nunca un tool_use sin su tool_result: ese estado parcial es el 400 permanente.
    return {"reply": texto, "cards": [], "historial": list(historial)}


async def responder_stream(historial, texto_usuario):
    """Un turno completo del cliente, en vivo. Async generator: yield de strings
    de status mientras el modelo trabaja, y un único yield final de dict
    {reply, cards, historial} — distinguible por su tipo (dict vs str).

    Async de punta a punta (MC.1): el loop es I/O puro — espera a la API, no
    calcula — así que N conversaciones son N corrutinas sobre un event loop, no
    N hilos del threadpool de anyio. Los tres tools locales se quedan sync: son
    microsegundos sobre una lista en memoria. Transporte, no cerebro — nada de
    esto se refleja en run_conversation del notebook (ver CLAUDE.md).
    """
    messages = list(historial[-MAX_HISTORY:])
    messages.append({"role": "user", "content": texto_usuario})
    cards = []

    for _ in range(MAX_TURNS):
        message = None
        try:
            async for paso in _una_llamada(messages):
                if isinstance(paso, str):
                    yield paso
                else:
                    message = paso
        # MC.3 — cadena tipada: antes, un solo `except APIError` le daba el mismo
        # mensaje a tres fallas muy distintas. El orden importa: RateLimitError y
        # BadRequestError son subclases de APIStatusError, van antes.
        except anthropic.RateLimitError:
            yield _fallo("Hay mucha demanda ahorita, dame unos segundos y vuelve a preguntar.", historial)
            return
        except anthropic.APIConnectionError:
            yield _fallo("Se me trabó la conexión, ¿me repites la pregunta?", historial)
            return
        except anthropic.BadRequestError:
            log.exception("BadRequestError en un turno — se resetea la sesión")
            paso = _fallo("Tuve un problema con esta conversación y la reinicié. ¿Me repites tu pregunta?", historial)
            paso["reset"] = True   # procesar_turno rearma el historial desde el saludo
            yield paso
            return
        except anthropic.APIStatusError:
            yield _fallo("Algo falló de mi lado. Intenta de nuevo en un momento.", historial)
            return

        # exclude_none=True: get_final_message() regresa un ParsedMessage con un campo
        # extra "parsed_output" (None) en cada bloque, que la API rechaza al reenviarlo
        # (400: "Extra inputs are not permitted"). Con exclude_none desaparece.
        messages.append({"role": "assistant",
                         "content": message.model_dump(mode="json", exclude_none=True)["content"]})

        if message.stop_reason == "pause_turn":
            continue
        if message.stop_reason != "tool_use":
            texto = "\n".join(b.text for b in message.content if b.type == "text")
            yield {"reply": texto, "cards": cards, "historial": messages}
            return

        results, new_cards = _run_tools(message.content)
        cards.extend(new_cards)
        messages.append({"role": "user", "content": results})

    yield {"reply": "No pude completar la búsqueda. Pregúntale a alguien del piso.",
           "cards": cards, "historial": messages}


# --- HTTP ---
@asynccontextmanager
async def lifespan(app):
    db.migrate()          # sync, corre una vez antes de servir
    await db.pool.open()
    yield
    await db.pool.close()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # ponytail: acotar al dominio de Vercel una vez que exista
    allow_methods=["*"],  # el dashboard hace GET /api/me además del POST /chat
    allow_headers=["*"],
)


app.include_router(admin_routes.router)  # M1: CRUD de superadmin bajo /api/admin


@app.get("/api/me")
async def me(user: dict = Depends(auth.current_user)):
    tenant = plan = None
    if user["tenant_id"]:
        row = await db.query_one(
            "SELECT name, plan FROM tenants WHERE id = %s", (user["tenant_id"],)
        )
        if row:
            tenant, plan = row["name"], row["plan"]
    return {
        "email": user["email"],
        "role": user["role"],
        "tenant": tenant,
        "plan": plan,
        "features": [],  # M6 llena esto desde PLAN_FEATURES[plan]
    }


def _historial_inicial():
    # Primer mensaje de la sesión: prefill del saludo como turno de assistant ya
    # "dicho". La API exige messages[0] == "user" — el trigger solo cumple esa
    # regla, nunca se le muestra al cliente (ver GREETING arriba).
    return [
        {"role": "user", "content": "(customer opened the chat)"},
        {"role": "assistant", "content": [{"type": "text", "text": GREETING}]},
    ]


@dataclass
class Session:
    historial: list
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_seen: float = field(default_factory=time.monotonic)


# ponytail: dict EN PROCESO — se pierde en cada restart/redeploy y NO tolera
# multi-instancia. Moverlo a Redis/Postgres es precondición de escalar a 2+
# instancias de Railway, no una optimización (ver PLAN-DASHBOARD.md).
SESSIONS: dict[str, Session] = {}


def get_session(session_id):
    now = time.monotonic()
    # ponytail: barrido inline O(n) por request — cierra la fuga de memoria de
    # MC.2 (cada QR nuevo crea un session_id y nada lo borraba). Hoy son decenas
    # de sesiones vivas; si llegan a miles, heap por last_seen o Redis. El guard
    # del lock evita barrer una sesión con un turno en vuelo.
    for sid, s in list(SESSIONS.items()):
        if now - s.last_seen > SESSION_TTL and not s.lock.locked():
            del SESSIONS[sid]
    sess = SESSIONS.get(session_id)
    if sess is None:
        sess = SESSIONS[session_id] = Session(historial=_historial_inicial())
    sess.last_seen = now
    return sess


async def procesar_turno(session_id, mensaje):
    """Serializa el turno contra su sesión y persiste el historial. Async
    generator de dicts listos para SSE: {"status": ...} en vivo, y
    {"reply", "cards"} al cerrar.

    El lock se toma AQUÍ, no en chat_endpoint: StreamingResponse corre el
    generador de forma perezosa, después de que el endpoint ya regresó, así que
    tomarlo antes no serializa nada. Un doble tap (o dos pestañas) sobre el mismo
    session_id espera en vez de pisar el historial y perder un turno (MC.2).
    """
    sess = get_session(session_id)
    if sess.lock.locked():
        yield {"status": "Espera, sigo con lo anterior…"}
    async with sess.lock:
        try:
            async with asyncio.timeout(TURN_DEADLINE):
                async for paso in responder_stream(sess.historial, mensaje):
                    if isinstance(paso, str):
                        yield {"status": paso}
                        continue
                    sess.historial = _historial_inicial() if paso.get("reset") else paso["historial"]
                    sess.last_seen = time.monotonic()
                    yield {"reply": paso["reply"], "cards": paso["cards"]}
        except TimeoutError:
            # Venció el deadline: no se toca sess.historial (invariante de MC.3).
            log.warning("turno excedió %ss (sesión %s)", TURN_DEADLINE, session_id)
            yield {"reply": "Esto está tardando más de lo normal. ¿Me repites la pregunta?", "cards": []}


class ChatRequest(BaseModel):
    session_id: str
    message: str


@app.post("/chat")
async def chat_endpoint(req: ChatRequest):
    async def eventos():
        # SSE: cada evento es "data: <json>\n\n". procesar_turno ya entrega los
        # dicts con su forma final (status o reply); aquí solo se serializan.
        async for paso in procesar_turno(req.session_id, req.message):
            yield f"data: {json.dumps(paso, ensure_ascii=False)}\n\n"

    return StreamingResponse(eventos(), media_type="text/event-stream")
