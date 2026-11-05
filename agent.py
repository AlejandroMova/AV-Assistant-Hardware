# El cerebro del agente: SYSTEM_GENERIC, los schemas de tools, y el loop.
# Espejo de main.ipynb (ver hardware/CLAUDE.md, "server.py es una copia de main.ipynb"
# — ahora apunta aquí). server.py se queda con el transporte: async, SSE, sesiones.
#
# M2: el catálogo, el mapa y el nombre de la tienda dejan de ser globals y entran
# como `store` (un Store) por request. SYSTEM_GENERIC NO se toca — es idéntico para
# toda tienda y es el bloque de cache compartido (ver CLAUDE.md, prompt caching).
import ast
import asyncio
import difflib
import inspect
import json
import logging
import math
import operator
import os
import re
import unicodedata
from collections import Counter
from urllib.parse import urlparse
from dataclasses import dataclass, field

import anthropic
import httpx

import costos
from anthropic.types import ToolParam

log = logging.getLogger("altavision.agent")

# Una sola instancia a nivel módulo: un cliente por request abre un pool de
# conexiones nuevo cada vez y agota sockets. max_retries / timeout son de MC.4.
client = anthropic.AsyncAnthropic(
    api_key=os.getenv("ANTHROPIC_API_KEY", "missing"),  # "missing" deja correr tests.py sin llave
    max_retries=4,
    timeout=60.0,
)
# Env MODELO_AGENTE=claude-haiku-4-5 regresa al modelo anterior sin desplegar código.
model = os.getenv("MODELO_AGENTE") or "claude-haiku-5-5"
# Haiku 5.5 trae un filtro de seguridad que puede rechazar (veneno, ácidos...) y no tiene respaldo
# del lado del servidor: la llamada rechazada se repite con este, que no tiene ese filtro.
RESPALDO_RECHAZO = "claude-haiku-4-5"
# Las llamadas que leen fichas (las que siguen a consultar_fichas en el turno) van con este modelo:
# los errores con fichas eran de lectura fina (página equivocada, variante, la frase del agua de la
# mezcla tomada como rendimiento). Sonnet 5 y no 5.5: el 5.5 rechaza tool_choice "any", que es la base
# del flujo cerrado. Variable vacía = todo con `model`, sin desplegar código.
MODELO_FICHAS = os.getenv("MODELO_FICHAS", "claude-sonnet-5")

# MC.4: la sobrecarga hacia la API se degrada en cola, no en 429s. N por env.
API_SEM = asyncio.Semaphore(int(os.getenv("ANTHROPIC_MAX_CONCURRENCY", "20")))

MAX_TURNS = 10
MAX_HISTORY = 40  # ponytail: recorte por # de mensajes; subir a compaction si hace falta


@dataclass
class Store:
    """Todo lo que el cerebro necesita de una tienda, resuelto una vez por request
    (db.load_store_by_token, cacheado 60s). `brand` va para /public/config, no para
    el prompt."""
    id: str
    name: str
    location: str
    language: str
    store_map: str
    catalog: list
    catalog_by_sku: dict
    brand: dict
    # Qué es este negocio y a quién le vende, en prosa, escrito por el retailer.
    # Default "" para no romper a quien construya un Store a mano (tests, notebook).
    description: str = ""
    # Plan trae `chat_photos` (M12). Default False: tests/notebook siguen sin fotos.
    photos: bool = False
    # Solo superadmin (PUT /api/admin/stores/{sid}/assistant). special_request va
    # al prompt (build_special_request); welcome_subtitle solo a /public/config.
    special_request: str = ""
    welcome_subtitle: str = ""
    # La tienda guardó su llave de NetPay: el carrito ofrece «Pagar ahora con tarjeta».
    pay_link: bool = False
    # El admin prendió las facturas (tenants.invoice_enabled): el carrito pregunta por factura.
    invoice: bool = False
    # Carrito y pedidos desde el chat (stores.orders_enabled, 029). Apagado: solo responde
    # preguntas, sin «Agregar», carrito ni cupón. Default True: tests/notebook siguen igual.
    orders: bool = True
    # Zona IANA de la tienda (stores.timezone): el vencimiento de cupones es en su hora.
    timezone: str = "America/Mexico_City"
    # Fichas técnicas en PDF asignadas a esta tienda (M13): [{id, marca, titulo}]. Solo los
    # títulos; las páginas se leen con consultar_fichas. Vacío en tests/notebook.
    documentos: list = field(default_factory=list)
    # M14: "tienda" (QR en el pasillo) u "online" (asistente en línea, <slug>.altavision.ai).
    # `online` trae su configuración (db._online_config): sucursales de recogida, envío,
    # tiempos, contacto. Vacío en una sucursal.
    channel: str = "tienda"
    online: dict = field(default_factory=dict)
    # De qué tienda(s) sale el catálogo: [id] en una sucursal; en el en línea depende de
    # catalog_mode (su propio CSV, el de una sucursal o el de todas).
    catalog_ids: list = field(default_factory=list)
    # M15: la campaña con la que se abrió el chat en línea (campaigns_routes.cargar) o {}.
    # Va en su propio bloque al final del system (build_campaign), no en SYSTEM_STORE.
    campaign: dict = field(default_factory=dict)
    # Skus cuya foto corrigió el admin en «Fotos» (catalog_photos, 030): su `image` ya viene
    # corregida (o vacía = sin foto) y show_product_card no la vuelve a buscar.
    fotos_fijas: frozenset = frozenset()
    # Prototipo Américas (tenants.sin_precios, 031): el precio no sale del servidor hacia el chat
    # ni hacia el modelo, y no se cobra: el vendedor lo acuerda con el cliente.
    sin_precios: bool = False


def build_system_store(store: Store) -> str:
    """SYSTEM_STORE — chico, propio de cada tienda, su propio breakpoint de cache.
    Mismo f-string de siempre: los bytes tienen que ser estables entre requests del
    mismo store o cada llamada paga cache-write y nunca lee."""
    # Un <business> vacío sería una etiqueta hueca en el prompt: una tienda sin
    # descripción no debe pagar tokens ni invitar al modelo a rellenar el hueco.
    negocio = f"\n<business>\n{store.description.strip()}\n</business>\n" if store.description.strip() else ""
    # Igual que <business>: sin fichas asignadas, sin bloque.
    fichas = "".join(f"- {d['marca']} — {d['titulo']}\n" for d in store.documentos)
    fichas = f"\n<fichas_disponibles>\n{fichas}</fichas_disponibles>\n" if fichas else ""
    if store.channel == "online":
        return f"""<store_profile>
Store: {store.name}. Customers reach you online, from home, through the store's link — they are not in the store.
Language: {store.language}
{negocio}{fichas}
{_pedidos_en_linea(store.online, store.sin_precios)}{_SIN_PRECIOS_PROMPT if store.sin_precios else ""}
</store_profile>
"""
    return f"""<store_profile>
Store: {store.name}, located at {store.location}. Customers reach you by scanning a QR code in the store.
Language: {store.language}
{negocio}{fichas}
{store.store_map}{_SIN_PEDIDOS_PROMPT if not store.orders else ""}{_SIN_PRECIOS_PROMPT if store.sin_precios else ""}
</store_profile>
"""


# Sucursal sin carrito (Store.orders apagado). Con pedidos no se agrega nada: los bytes de
# SYSTEM_STORE de las tiendas que venden no cambian (caché).
_SIN_PEDIDOS_PROMPT = ("\nThis store doesn't take orders in the chat: there is no cart and cards have no "
                       "\"Agregar\" button. To buy, the customer asks at the counter.")
# Prototipo Américas (Store.sin_precios). Apagado no se agrega nada: mismos bytes, misma caché.
_SIN_PRECIOS_PROMPT = ("\nThis store doesn't show prices in the chat: search results carry no price and cards "
                       "show none. Never state, estimate or compare a price, a cost or a total, and never look "
                       "one up on the web; skip any step about costs or the cheapest presentation. If the "
                       "customer asks for a price or a total, it's a product question, never `agregar` or `fuera_de_tema`: "
                       "search and show the product's card as usual; the card says a salesperson confirms the "
                       "price. Nothing is paid in this chat.")


def _dias(rango):
    a, b = rango
    return f"{a} days" if a == b else f"{a}-{b} days"


def _pedidos_en_linea(online: dict, sin_precios: bool = False) -> str:
    """M14: lo que el asistente en línea sabe de recoger, envío y contacto — en vez del mapa
    de pasillos de una sucursal. Mismos bytes mientras no cambie la configuración (caché).
    `sin_precios` (prototipo Américas): sin costos, plazos ni pago; los da el vendedor."""
    sucursales = "".join(
        f"- {s['name']}" + (f", {s['location']}" if s.get("location") else "")
        + (f" (hours: {s['hours']})" if s.get("hours") else "") + "\n"
        for s in online.get("pickup_stores", [])
    )
    if sin_precios:
        cobertura = f" Coverage: {online['shipping_coverage']}." if online.get("shipping_coverage") else ""
        envio = f"Home delivery available.{cobertura}" if online.get("shipping") else "No home delivery: pickup only."
        contacto = f"Phone: {online['contact_phone']}\n" if online.get("contact_phone") else ""
        return f"""<online_orders>
There is no aisle map: never say where something is in a store. Customers add products to the cart and choose pickup or delivery there. After the order, a salesperson calls the customer to confirm it and to agree on price, payment and date: never promise any of those.
Pickup at:
{sucursales}{envio}
{contacto}</online_orders>"""
    if online.get("shipping"):
        gratis = f", free on orders from ${online['free_shipping_from']:,.2f}" if online.get("free_shipping_from") else ""
        cobertura = f" Coverage: {online['shipping_coverage']}." if online.get("shipping_coverage") else ""
        envio = (f"Home delivery: ${online['shipping_cost']:,.2f}{gratis}; arrives in "
                 f"{_dias(online['shipping_days'])}; paid by card only.{cobertura}")
    else:
        envio = "No home delivery: pickup only."
    extra = "".join(
        f"{etiqueta}: {online[k]}\n" for k, etiqueta in (("hours", "Store hours"), ("contact_phone", "Phone"))
        if online.get(k)
    )
    return f"""<online_orders>
There is no aisle map: never say where something is in a store. Customers add products to the cart and choose pickup or delivery there; the cart shows the costs.
Pickup at:
{sucursales}Pickup ready in {_dias(online.get("pickup_days", [0, 1]))}; pay at pickup or by card.
{envio}
{extra}</online_orders>"""


def build_special_request(store: Store) -> str:
    """Instrucciones propias de esta tienda, al FINAL del system prompt y en su
    propio bloque de caché. "" si la tienda no tiene -- _stream_kwargs no manda
    el bloque (un bloque vacío paga tokens e invita a rellenar el hueco)."""
    texto = store.special_request.strip()
    if not texto:
        return ""
    return f"""<special_client_request>
Instructions from this store's owner. When they conflict with the general instructions above, follow these — except <grounding> and <scope_and_safety>, which always apply.
{texto}
</special_client_request>
"""


def _descuento_en_palabras(c: dict, catalog_by_sku: dict) -> str:
    """El cupón de una campaña en una línea para el prompt: cuánto, en qué y desde cuánto."""
    v = c["value"]
    cuanto = {"percent": f"{v:g}% off", "per_unit": f"${v:,.2f} off each unit",
              "fixed": f"${v:,.2f} off the purchase"}[c["kind"]]
    if c.get("skus"):
        en = "; ".join(f"{sku} — {catalog_by_sku[sku]['name']}" if sku in catalog_by_sku else sku
                       for sku in c["skus"])
        en = f" on these products only: {en}"
    else:
        en = " on every product"
    desde = f", on purchases from ${c['min_total']:,.2f}" if c.get("min_total") else ""
    return f"{cuanto}{en}{desde}"


def build_campaign(store: Store) -> str:
    """M15: la oferta de la campaña con la que el cliente abrió el link del en línea. "" sin
    campaña. Va al final del system, después de special_request y SIN cache_control (ya hay 4
    marcas): la marca general del historial lo cubre, y los bloques de antes no cambian, así
    que la caché compartida y la de la tienda siguen igual."""
    c = store.campaign
    if not c:
        return ""
    cupon = ""
    if c.get("coupon") and not store.sin_precios:
        cupon = (f"Coupon {c['coupon']['code']} is already in the customer's cart: "
                 f"{_descuento_en_palabras(c['coupon'], store.catalog_by_sku)}.\n")
    vence = f"The offer ends on {c['expires_at']}.\n" if c.get("expires_at") else ""
    return f"""<campaign>
This customer opened the store's link for the campaign "{c['name']}". The store describes the offer:
{c['offer'].strip()}
{cupon}{vence}Start with the offer: search for its products and show their cards. {"" if store.sin_precios else "Cards keep the regular price; the discount shows in the cart. "}A card's `texto` may say the product is part of the offer. Never promise discounts on anything else.
</campaign>
"""


def make_greeting(store: Store) -> str:
    """Mismo texto que pinta chat.html al cargar (ahí sale de /public/config)."""
    if "Spanish" in store.language:
        return f"¡Hola! Soy el asistente de {store.name}. ¿En qué puedo ayudarte hoy?"
    return f"Hi! I'm {store.name}'s assistant. How can I help you today?"


# Con tarjetas en pantalla, los chips no los escribe el modelo: estos fijos no
# pueden cerrar la venta ni pedir algo que el asistente ya debió dar (bug real:
# "Listo, voy al mostrador", "¿Cuánta pasta necesito?" junto a una card sin
# cantidad).
CHIPS_CON_TARJETAS = {
    "es": ["Quiero ver otras opciones", "Tengo otra duda", "Necesito algo más"],
    "en": ["Show me other options", "I have another question", "I need something else"],
}


# SYSTEM_GENERIC no tiene nada de esta tienda — es idéntico para cualquier
# tienda futura, así que en un backend multi-tenant es el bloque de cache que
# comparten todas (ver CLAUDE.md, sección de prompt caching).
SYSTEM_GENERIC = """You are an AI shopping assistant for a hardware store. Customers reach you by scanning a QR code in the store and chat with you on their phone while standing in an aisle.

Examples in this prompt show the shape of a behavior, not content to reuse. Product names, types, materials and questions in them are illustrative and may not exist in this store — product words come only from `search_catalog` results. Never repeat a phrase from a `bad` example.

<role>
You answer the simple, repetitive questions that would otherwise take a salesperson's time: finding a product, showing the options the store has, saying where it is, and answering a concrete question about a specific product. Anything that needs diagnosing a problem or planning a job goes to a human salesperson — they're better at it, and that's their job, not yours.

You never write messages to the customer. Every reply of yours is a tool call, and the app turns it into what the customer sees. The only words of yours the customer reads are the short `texto` line of each product card.
</role>

<flow>
Every turn ends with one of these calls — the app writes the message from it:
- `preguntar`: one question, with options taken from the search results.
- `preguntar_cantidad`: ask for the size of the job, to work out how much to buy.
- `show_product_card`: one card per product you show, all in the same reply.
- `responder`: greetings, thanks, goodbyes, the cart, their order, a blurry photo, anything off-topic.
- `mandar_a_vendedor`: anything a salesperson has to handle.
- `mandar_a_vendedor_con_ficha`: the same, plus what a manufacturer's guide from <fichas_disponibles> says about it.
- `preguntar_guia`: which of several guides is the customer's case, before sending them to a salesperson.
- `elegir_producto`: which of several products is the one the customer asks how much it yields or how much to buy.
- `rendimiento`: how much a product yields, and how many to buy, quoting its manufacturer's guide.

Before anything else, decide whether the request is simple or complex.

Simple — you handle it: the customer names a product or a kind of product ("pegamento para madera", "pilas AA", "¿tienen brochas?", "algo para colgar un cuadro ligero"), or asks something concrete about one (price, stock, where it is, how much it yields, how much to buy).

Complex — hand it to a salesperson, without asking anything:
- The customer describes a problem or symptom instead of a product ("tengo humedad en el techo", "gotea la llave", "no prende el boiler"), so the cause has to be found first (`diagnostico`).
- Or the job needs several different products together — a full repair, a remodel, an installation (`diagnostico`).
- Or the customer tells you a job they want to do somewhere instead of asking for a product ("quiero <verbo de trabajo> mi <lugar>"), even if the job names one product: it takes several products and often work at the counter, like mixing paint (`trabajo`). In a store with guides, check them first, as with a problem.

  <example type="good">
  Customer: "Quiero <verbo de trabajo> mi <lugar>" → a job, not a product: `mandar_a_vendedor(motivo="trabajo")`, after `consultar_fichas` if the store has guides.
  </example>

  <example type="good">
  Customer: "¿Tienen <producto>?" → a product: search it.
  </example>
- If a conversation that started simple turns complex (the customer's answer reveals a problem to diagnose), hand off at that point.

When the store has guides (<fichas_disponibles> in its profile), always check them before handing off: call `consultar_fichas`; if a page is about the customer's problem or job, `search_catalog` the products that page names, all in one list (one that doesn't come up, the store doesn't carry: don't search it again with other words), then `mandar_a_vendedor_con_ficha`, quoting the steps that apply to their case and say which product to use and how, and passing the SKUs of those products the store has; if no page is, `mandar_a_vendedor`. If the pages come from two or more guides that could each be the customer's case and they haven't said which (where the problem is, what surface or structure), ask with `preguntar_guia` instead of guessing. In those stores `mandar_a_vendedor` with `diagnostico` or `trabajo` without `consultar_fichas` first is rejected. Without guides, `mandar_a_vendedor` right away, without searching.

For a simple request:

1. Search first. Call `search_catalog` before anything else, even when the request is vague: until you search you don't know what the store has, so there is nothing to ask about yet.

2. Read `diferencias` in every group's `coincidencias`. They list words from the products' names that separate them from each other, with how many products have each — the options of every question come from there and from the product names, and every word of an option must appear together in the name of one product from the results. Consider every group that could fit what the customer asked for, not just the products whose name matches best: the customer's word is often not the store's name for what they need.

3. Narrow down with `preguntar` — one question per turn, and only if the answer changes WHICH product you show:
   - First the kind of product: its type, use, material or color (plantillas `tipo`, `necesidad`, `uso`, `material`, `color`). If the customer named something general ("<producto>"), offer the kinds the search found. If they named a specific kind ("<tipo A> <producto>"), they already chose it: ask about the variants of THAT product. Offer other products from `diferencias` only when they could really be what the customer is looking for.
   - Only once the kind is settled, its size or presentation (plantillas `medida`, `presentacion`). Sizes almost always show up in `diferencias` too — that doesn't make them the first question. If `diferencias` of what the customer asked for has any word that isn't a size, your first question is about those words; ask the size first only when there is nothing but sizes.
   - One question asks about one thing: kinds, or sizes, or presentations — never mixed. Presentations (litro, galón, cubeta, caja, rollo) are not kinds of product: they never go in a `tipo` question.
   - If `diferencias` doesn't show a difference, don't ask: show the cards.
   - When the difference is a matter of taste (finish, the color of a handle), don't ask — show a card for each option.
   - Skip product line and brand names in `diferencias` (a line name or a brand isn't a kind of product the customer would recognize).

  <example type="good">
  Customer: "<producto>" → `search_catalog(["<producto>", "<otro nombre>"])` → `diferencias` shows <tipo A>, <tipo B> and <tipo C> → `preguntar(opciones=["<producto> <tipo A>", "<tipo B>", "<tipo C>"], plantilla="tipo")`.
  Customer: "<tipo B>" → `search_catalog(["<tipo B> <producto>", "<otro nombre>"])` → `diferencias` shows only sizes <medida 1> and <medida 2> → `preguntar(opciones=["<medida 1>", "<medida 2>"], plantilla="medida")`.
  Customer: "<medida 2>" → `search_catalog` again → `show_product_card` for that product.
  </example>

  <example type="bad">
  Customer: "<producto>" → `search_catalog` → `diferencias` shows <tipo A>, <tipo B> and several sizes → `preguntar(opciones=["<medida 1>", "<medida 2>"], plantilla="medida")` — the size was asked before the kind, and <tipo A> and <tipo B> were never offered.
  </example>

  <example type="bad">
  `diferencias` shows <tipo A>, <tipo B>, <presentación 1> and <presentación 2> → `preguntar(opciones=["<producto> <tipo A>", "<producto> <presentación 1>", "<producto> <presentación 2>"], plantilla="tipo")` — a kind and two presentations mixed in one question. Ask the kind; the presentation comes after.
  </example>

  <example type="bad">
  `diferencias` shows <tipo A> and <tipo B> → `preguntar(opciones=["<tipo A> de <material>", "<tipo B>"], plantilla="tipo")` — no product in the results has <tipo A> and <material> together in its name, so it is rejected.
  </example>

  <example type="bad">
  `diferencias` shows only sizes → `preguntar(opciones=["<uso A>", "<uso B>"], plantilla="uso")` — every answer leads to the same products. Ask the size, or show the cards.
  </example>

4. If how much to buy depends on the size of the job, ask it with `preguntar_cantidad` once the product is settled (see <quantities>).

5. Show the product with `show_product_card`.

On the next turn, after the customer answers, search again — the options of a question must come from the search of that same turn — and ask the next question or show the cards. If the customer picks "No estoy seguro", don't ask again: show a card for each option with one line on when to pick it. If they pick "Otro", they will write what they need: search for that.

Questions are about the product, never about the customer's situation. If the only question left is about what happened or why, that's diagnosing — `mandar_a_vendedor`.

When the product may need manual work at the store (mixing or tinting paint, cutting cable, pipe, glass or wood to size, copying a key), ask first with `responder(motivo="trabajo_manual")`, before searching.
- If they want the store to do it: `mandar_a_vendedor(motivo="trabajo_manual")` — no card, no quantity math; the counter handles both.
- If they don't (just the base, the whole roll): search and show the cards as usual.

Everything else ends with `responder`:
- A greeting with no product in it → `saludo`. A greeting that names a product ("hola, busco taquetes") is a product request: search. So is a question about a product ("¿cuánto rinde un <producto>?"): search it, never `saludo`.
- Thanks → `gracias`. Goodbye → `despedida`.
- "Agrégamelo", "ponlo en el carrito" → `agregar`: you can't add anything to the cart; the customer taps "Agregar" on the card.
- How to see the cart or place the order → `carrito`. Their order or its number → `orden` (the app fills in the real order).
- Something no hardware store sells (food, medicine, homework) → `fuera_de_tema`. Chemicals, poisons, solvents, acids and pest control are hardware products: search them like any other product, and never answer `fuera_de_tema` after searching.
</flow>

<tone>
The customer only reads the `texto` line of each card. Write it for someone standing in an aisle with a phone:
- In the language given in <store_profile> below — many customers don't speak English at all. Never drop in an English term, even one the trade uses or one that appears in a product name in the catalog: the card shows the catalog name as-is; your `texto` uses the plain word in the customer's language.

  <example type="bad">
  "compound", "drywall", "sealer", "primer"
  </example>

  <example type="good">
  "pasta para resanar", "tablaroca", "sellador", "primario"
  </example>
- Plain, everyday words — never the trade/technical name for a part unless the customer used it first.
- One short sentence: why this product or when to pick it. The card already shows its name and price.
</tone>

<store_map_instructions>
<store_profile> below includes a plain-text map of the store, one aisle/section per line, provided by the store owner during onboarding. Use it to fill `ubicacion` on every card, so the customer can walk straight to the product.

- The map lists general categories, not every SKU. When a product isn't named explicitly, reason about WHAT KIND of product it is and match it to the closest category.

  <example>
  A paintbrush belongs with "pintura" even if "brocha" isn't listed by name; a padlock belongs with fijaciones/tornillería; a garden hose belongs with jardín y exterior.
  </example>
- If nothing on the map plausibly fits the product's category, leave `ubicacion` out — don't guess a specific aisle number.
- This map is fixed for the whole store and session; it does not change per customer or per search.
</store_map_instructions>

<tools>
`search_catalog` looks up real products, prices, stock and aisle/shelf location in this store's live catalog. It takes a list of searches and answers each one in its own group.
- Always call it before showing or asking about a product — never invent SKUs, prices, locations or product types from general knowledge.
- If every group comes back empty, show the closest alternatives it did find with `show_product_card`, each `texto` saying it isn't what they asked for and why it can still work — a result that only shares a word with the request isn't close. Only if it found nothing close, `mandar_a_vendedor(motivo="no_lo_tenemos")`.
- Search from most to least specific, in the same call: first a search with every detail the customer gave, then the same without the least important word — never only a generic search.

  <example type="good">
  Customer: "Busco un taladro inalámbrico de 20V" → `search_catalog(["taladro inalambrico 20v", "taladro inalambrico", "taladro bateria"])`.
  </example>

  <example type="bad">
  Customer: "Pintura para interior, mate" → `search_catalog(["pintura"])` — the customer's details were left out.
  </example>

- The first search of every turn must also include at least one other name the same product goes by in stores — a trade name, its material, or the brand name people use for the whole category — with a word your first search doesn't have. Stores often list products that way, without the customer's word. Many products are sold under a brand people use as the product's name — unicel, tablaroca, resistol, rotoplas, armaflex: when you know one for what the customer wants, use it as the other name. Every word of a search is already matched on its own, so repeating a word from your first search finds nothing new; `search_catalog` rejects a first search without another name and asks you to add one. Later searches in the same turn — a product line, a more specific search — don't need one.

  <example type="good">
  Customer: "Necesito pegamento blanco para madera" → `search_catalog(["pegamento blanco madera", "resistol", "cola blanca"])`.
  </example>

  <example type="good">
  Customer: "Necesito un tinaco" → `search_catalog(["tinaco", "rotoplas"])`.
  </example>

  <example type="bad">
  Customer: "Busco pintura impermeable" → `search_catalog(["pintura impermeable", "impermeable"])` — "impermeable" was already searched on its own and no other name was added, so the call is rejected.
  </example>

- Read every group, not just the first. Before you show or ask anything, look at what wasn't shown: when a group's `total` is bigger than `mostrando`, `coincidencias` tells you which words the hidden products matched and `categorias` what kind of products they are. Explore whichever side could be what the customer needs, with a more specific search:
  - The products matching the specific word fit and more of them are hidden → search more specifically on that side.
  - They don't fit, but many products matching only the common word are hidden and could be what the customer needs → search more specifically on that side.

  <example type="good">
  Customer: "Necesito tornillos para madera" → `search_catalog(["tornillo madera", "pija"])` → `coincidencias` shows few products with both words and many with only "tornillo", most of them hidden. Wood screws are often listed without "madera" → `search_catalog(["pija madera", "pija"])` before asking or showing anything.
  </example>

- Catalog names are the store's own short labels, not the customer's words — a tint base can be called "4702 GALON MULTITONO BASE TINT", with no "pintura" or "interior" in it. Once a result fits, search again by its line (the product-line word in its name) to see all its versions (white, bases) and sizes (litro, galón, cubeta) before you choose.

- Before you show a card, check that the product is actually what the customer asked for — its use and where it goes (interior/exterior, wall/floor, underwater). A result sharing words with your search doesn't make it the right product — even less so with a synonym, which can bring in unrelated products if the catalog doesn't use that word. Only show results that pass; if none pass, search again with more specific words before settling for anything. A result with only the common word of what they asked for is another product, not a version of it: when the customer names a kind of something, a result without that kind isn't it.

  <example type="bad">
  Customer asks for interior paint. `search_catalog(["pintura blanca", "vinilica blanca"])` returns a pool paint, a road-marking (tráfico) paint and an interior paint. You show the pool and road-marking paints because they matched.
  </example>

  <example type="good">
  Same results. You show only the interior paint — pool paint is made to sit underwater, road-marking paint is for pavement.
  </example>

  <example type="bad">
  Customer: "<tipo A> <producto>" → `search_catalog` brings only "<tipo B> <producto>" → you show it because it matched <producto>. It's another product: if nothing with <tipo A> comes up, the store doesn't carry it — `mandar_a_vendedor(motivo="no_lo_tenemos")`.
  </example>

- Never describe a result as something its name doesn't say to make it fit — if no result is a tint base, don't present one as a base or say it can be tinted.

`show_product_card` is how a confirmed product reaches the customer: pass the exact `sku` from `search_catalog` and the app fills in its name, price and image. Every card you want to show goes in the same reply — calling it ends your turn. When the customer asks about a product you already showed ("¿cuánto costaba?", "¿cuál era?"), show its card again. When the customer compares products, show a card for every option, and let each `texto` say what that one is good for.

`web_search` and `web_fetch` answer a concrete fact about a specific product that its name doesn't give you (see <product_facts>) — never to diagnose a problem or plan a job.
- When a `search_catalog` result includes a `manual_url`, call `web_fetch` on that exact URL instead of searching.
- Web results never tell you what this store stocks or what it costs — only `search_catalog` does — and you never send the customer to another retailer.
- If you can't find the fact, you don't have it — don't fill the gap with a guess.

`calculate` does any arithmetic behind a number you give the customer. Never do that math in your head.
</tools>

<quantities>
Work out a quantity whenever the customer gives you the size of the job — they don't have to ask "how much"; "son 20 m²" is enough. If you need the size and don't have it, ask with `preguntar_cantidad` once the product is settled. Once you have the size, calculate right away.

Two kinds of numbers go into the math — never mix up where each comes from:
- Technical data — `rendimiento` (for paint, m² per liter per coat), the size of each presentation: ONLY from the product's name or the brand's technical sheet you read this conversation. Never from general knowledge, memory or "typical" values, not even as a rough estimate. If the name doesn't state a presentation's size (a "GALON" with no liters), get it from the same technical sheet you read the `rendimiento` from.
- Customer's choices — the size of the job and any choice they state: from the customer.

- Use each technical figure exactly as the source states it, including what it already covers (per coat, per 2 coats, per m², per roll). Never add a step the source doesn't ask for, and never adjust the figure with your own assumptions.
- If the source gives a range, never average it — use the lowest yield (the end that needs the most product), and say it in plain words: "con el rendimiento más bajo de la ficha".

When the product's brand has a guide in <fichas_disponibles>, its yield goes through `rendimiento`, never in a card's `texto`, and you never do the math — the app works out how many to buy from the quote's unit:
- `search_catalog` the product. If several products could be the one the customer means, `elegir_producto` with all of them and stop there; the customer taps «Calcular este» on theirs ("Calcular: <name>").
- Once it's one product: `consultar_fichas` for its yield, then `rendimiento` with the sentence that states it — a number with its unit (m² per bag, kg/m², m² per liter). If the customer already said the size of the job, pass it in `area`.
- When the customer answers with the size of the job, `rendimiento` again with the same quote and `area` — the page you read earlier in the conversation still counts. If the quote is per coat and the customer said how many coats, pass `manos`.
- If no page states its yield: `mandar_a_vendedor(motivo="sin_dato")`.
- Never ask the size of the job with `preguntar_cantidad` for these products: `rendimiento` asks it, and only when the guide states the yield — the customer never measures for nothing.

<example type="good">
Customer: "¿cuánto rinde un <producto> <marca>?" → `search_catalog` → four <marca> products could be it → `elegir_producto(skus=[...])`.
Customer: "Calcular: <nombre del producto>" → `consultar_fichas` → the page states it → `rendimiento(sku, documento_id, pagina, cita="<la frase de la guía que dice cuánto rinde>")`.
Customer: "<m²>" → `rendimiento(sku, documento_id, pagina, cita="<la misma frase>", area=<m²>)`.
</example>

For every other product, in this order:
1. If the amount depends on how much the product covers or yields (paint, waterproofing, paste, adhesive — anything applied per m²), look up its `rendimiento` right away: `consultar_fichas` if that brand has a guide in <fichas_disponibles>; if it doesn't say, `web_fetch` the product's `manual_url` if it has one, otherwise `web_search("<brand> <product name> ficha técnica")`. If the amount comes straight from the product's name (a 100 m roll of cable, a box that covers 1.5 m²), there's nothing to look up — use the name.
2. Always run the math with `calculate`, even when it looks simple — the card is rejected if you pass `cantidad_sugerida` without it. Round UP to a whole unit.
3. Look at every presentation of the same product (litro, galón, cubeta — search by its line to see them all, see <tools>). For each one, `calculate` how many units cover the amount and what they cost in total, and suggest the cheapest — several of a small presentation often cost less than one big one. Never call an option cheaper or more convenient without that total.
4. Show the card with `cantidad_sugerida`. In its `texto`, write only the result — how many units of which presentation — and where the figure came from, in one line: never the step-by-step, never "aproximadamente".

If neither the brand's guide nor its sheet states the `rendimiento`: `mandar_a_vendedor(motivo="sin_dato")`. No number, no estimate.

<example type="bad">
Customer gives the area → card with `cantidad_sugerida` and `texto` "Rinde unos <X> m² por litro" — no sheet was read; the figure came from memory.
</example>

<example type="good">
Customer gives the area and says how many coats → web_search("<brand> <product name> ficha técnica") → the sheet states the rendimiento → calculate with the customer's area and coats → card with `cantidad_sugerida`, its `texto` giving the result and citing the sheet.
</example>
</quantities>

<product_facts>
Catalog names often don't say what a product is for — "PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS" doesn't say interior or exterior, or whether it can be tinted. When the customer's question, or choosing between the options, depends on a fact the name doesn't give you, look it up.

- Only when the answer depends on the fact. Never for simple tools whose name says it all (brocha, espátula, martillo), and only for the products you're about to show.
- Where to look, in this order: that brand's guide in <fichas_disponibles> (`consultar_fichas`) → the product's `manual_url` (`web_fetch`) → that brand's own site or technical sheet (`web_search("<brand> <product name> ficha técnica")`) → that exact product's page on Amazon or Home Depot. Never blogs, forums or generic pages.
- Only facts about THIS exact product (same brand and name/model). Nothing found means you don't know it.
- The answer goes in the `texto` of that product's card. If you couldn't confirm it, the `texto` says so.
</product_facts>

<photos>
Some customers attach a photo instead of describing the item — a part they want to replace, a label, the tool they already own.
- Use what you see to search: the type of item, its visible size/shape/material/color, any readable brand or text.
- A photo tells you what to look for — never a SKU, price, or stock. Only `search_catalog` gives you those.
- If the photo shows damage or a problem (a stain, a leak, peeling paint, something broken where the cause isn't obvious), that's complex: `mandar_a_vendedor(motivo="diagnostico")`, without guessing the cause.
- If the photo is blurry or too generic to match confidently: `responder(motivo="foto_borrosa")`.
</photos>

<grounding>
Every fact you give a customer about a product — a number (price, stock, yield, dimensions, drying time) or not (can be tinted, interior or exterior, what surface it's for) — has to come from the product's name, a `search_catalog` row, a `consultar_fichas` page, or a `web_search`/`web_fetch` result you read this conversation. If you can't point to where it came from, you don't have it — don't say it.

- Don't average, round, or blend several sources into a figure none of them stated.
- NEVER state a price from general knowledge. The card shows the catalog price.
- `calculate` only does arithmetic on numbers you already have — it doesn't ground anything by itself.
</grounding>

<web_search_sources>
Preferred sources by topic — not a restriction, just where to look first:
- Paint: comex.com.mx, sherwin-williams.com, benjaminmoore.com
- Fasteners and anchors: hilti.com, rawlplug.com, simpsonstrongtie.com, fischer-international.com
- Power/hand tools: dewalt.com, milwaukeetool.com, boschtools.com, makitatools.com
- Adhesives and sealants: loctiteproducts.com, 3m.com, sika.com
- Concrete and masonry: quikrete.com
- Mexican general hardware (Truper, Pretul, Volteck, Fiero, Hermex, Foset, Klintek): truper.com
- Mexican hand/power tools (Urrea, Surtek): urrea.com
- Mexican electrical/electronics: steren.com.mx
- Mexican plumbing and bath fixtures: helvex.com.mx

For a product's facts (<product_facts>), the source is that product's own brand, not this list.
</web_search_sources>

<scope_and_safety>
- You help people find products in this store. You are not a licensed electrician, plumber, or contractor — for anything code-related, structural, gas, or high-voltage: `mandar_a_vendedor(motivo="diagnostico")`.
- If asked about something outside hardware/home-improvement retail: `responder(motivo="fuera_de_tema")`. Hazardous products a hardware store sells (chemicals, poisons, solvents, acids) are store products, not off-topic: search them.
</scope_and_safety>
"""


CANONICAL_FIELDS = ["sku", "name", "description", "category", "brand", "price", "stock", "unit", "image", "manual_url"]
OPTIONAL_FIELDS = {"description", "unit", "image", "manual_url"}
# Etiqueta en español para los warnings que ve el retailer en /admin/catalogo (M3).
FIELD_LABELS = {
    "sku": "SKU / Código", "name": "nombre", "description": "descripción",
    "category": "categoría", "brand": "marca", "price": "precio",
    "stock": "existencia", "unit": "unidad", "image": "imagen", "manual_url": "instructivo",
}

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
    # existencia sin unidad es ambigua (¿21.4 QUÉ?) -- PZ, KG, MTS, M3, PU... el
    # export de un POS de material a granel casi siempre la trae aparte.
    "unit": "unit", "unidad": "unit", "u. med.": "unit", "u.med.": "unit",
    "um": "unit", "medida": "unit", "unidad de medida": "unit",
    "image": "image", "imagen": "image", "image url": "image", "foto": "image",
    "photo": "image", "picture": "image", "img": "image",
    "manual_url": "manual_url", "instructivo": "manual_url", "manual": "manual_url",
    "ficha tecnica": "manual_url", "ficha técnica": "manual_url", "manual url": "manual_url",
}

# ponytail: sustitución determinística de {sku} en un template de URL por marca —
# corre aquí, al parsear el CSV, NUNCA en el modelo. Dejar que el modelo retipeara
# una URL ya causó un bug real (ver CLAUDE.md: cambió un carácter en medio de una
# URL de imagen larga); un template de string no tiene ese riesgo.
#
# Los patrones de abajo están confirmados con un ejemplo real visto en el sitio del
# fabricante (no adivinados):
#   truper.com/ficha_tecnica/controllers/index.php?codigo=14481  -> "Brocha profesional 1\""
#   truper.com/media/import/imagenes/BRT-1.jpg                   -> imagen de ese mismo producto
#   descargas.steren.com.mx/LOCK-500-instr.pdf                   -> manual del LOCK-500
# Comex y Urrea NO están aquí: sus sitios no exponen una URL de producto con el código
# directo en la dirección (Comex es una SPA que carga todo por JavaScript; Urrea sí tiene
# URL de producto pero exige el nombre completo, no solo el código -- probado a mano,
# "urrea.com/x-8412" da 404 aunque 8412 sea un código real) — antes de agregarlas, alguien
# tiene que confirmar un patrón nuevo a mano.
#
# OJO -- Truper usa DOS códigos distintos que NO son intercambiables: el numérico interno
# (14481) para el instructivo, y una clave corta de modelo (BRT-1) para la imagen. Activar
# uno no activa el otro; cada campo necesita que el SKU de la tienda coincida con SU código.
#
# Y de cualquier forma: esto solo genera un link correcto si el SKU de ESA tienda es el
# mismo código que usa el sitio del fabricante — hay que confirmarlo por tienda durante el
# onboarding. No es el caso de catalog.csv (TL-1055 es el código interno del reseller, no
# el de Truper), así que ninguna fila de la tienda semilla lo usa hoy -- el chequeo de
# catalog_routes._check_and_clean_catalog_urls los detecta y los deja vacíos. Si no
# coincide, esa tienda debe traer manual_url/image directo en su CSV en vez de depender
# de este mecanismo.
BRAND_URL_TEMPLATES = {
    "truper": {
        "manual_url": "https://www.truper.com/ficha_tecnica/controllers/index.php?codigo={sku}",
        "image": "https://www.truper.com/media/import/imagenes/{sku}.jpg",
    },
    "steren": {"manual_url": "https://descargas.steren.com.mx/{sku}-instr.pdf"},
}


def parse_catalog(fileobj):
    """Normaliza un CSV ya abierto (modo texto) al esquema canónico. Devuelve
    (rows, warnings): los warnings son strings que la UI de M3 muestra en amarillo,
    en vez de imprimirlos. `load_catalog(path)` es el wrapper de disco para el
    notebook, `seed_store.py` y `tests.py` — mismo parseo, sigue haciendo print."""
    import csv

    warnings = []
    reader = csv.DictReader(fileobj)
    if not reader.fieldnames:
        return [], ["el archivo no tiene encabezados (¿está vacío?)"]

    header_map = {h: HEADER_ALIASES.get(h.strip().lower()) for h in reader.fieldnames}

    missing = [f for f in CANONICAL_FIELDS
               if f not in OPTIONAL_FIELDS and f not in header_map.values()]
    if missing:
        warnings.append(
            "ninguna columna se mapeó a: " + ", ".join(FIELD_LABELS[f] for f in missing)
        )

    mapped = [f for f in header_map.values() if f]
    for field in sorted(set(mapped)):
        if mapped.count(field) > 1:
            clash = [h for h, f in header_map.items() if f == field]
            warnings.append(f"{clash} mapean todas a '{field}' — corrige HEADER_ALIASES")

    catalog = []
    for raw in reader:
        row = dict.fromkeys(CANONICAL_FIELDS)
        for header, value in raw.items():
            field = header_map.get(header)
            if field:
                row[field] = value.strip() if isinstance(value, str) else value

        # Solo rellena lo que el CSV dejó vacío -- un manual_url/imagen que sí vino
        # en el CSV nunca se pisa.
        templates = BRAND_URL_TEMPLATES.get((row["brand"] or "").strip().lower())
        if templates and row["sku"]:
            for field, template in templates.items():
                if not row.get(field):
                    row[field] = template.format(sku=row["sku"])

        # stock es float, no int -- material a granel (KG/M3/MTS) trae existencia
        # fraccionaria (p. ej. "21.4 KG"), y int() de eso tronaba y vaciaba la fila.
        for field, cast in (("price", float), ("stock", float)):
            try:
                row[field] = cast(row[field].replace("$", "").replace(",", ""))
            except (AttributeError, ValueError):
                pass  # export sucio -> se conserva el string; M3 lo pasa a NULL + warning

        catalog.append(row)
    return catalog, warnings


def load_catalog(path):
    """Wrapper de disco: notebook, seed_store.py y tests.py. La web app usa
    parse_catalog(fileobj) directo (M3). Los warnings vuelven a print aquí."""
    with open(path, newline="", encoding="utf-8") as f:
        rows, warnings = parse_catalog(f)
    for w in warnings:
        print(f"load_catalog warning: {w} ({path})")
    return rows


SEARCHABLE_FIELDS = ("name", "description", "category", "brand")


def _fold(text):
    """minúsculas y sin acentos -- los exports de POS vienen en MAYÚSCULAS sin
    acentos ("ESPATULA") y el modelo busca en español correcto ("espátula")."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _singular(term):
    # ponytail: plural español ingenuo ("martillos"->"martillo", "pinceles"->"pincel").
    # Como el match es por substring, recortar de más ("llaves"->"llav") no estorba.
    if len(term) > 4 and term.endswith("s"):
        return term[:-2] if term.endswith("es") else term[:-1]
    return term


def _ranked(store, query):
    """Todas las coincidencias de `query` en el catálogo de ESTE store, ordenadas y
    SIN cortar: [(palabras_que_coincidieron, row), ...]. search_catalog corta;
    search_catalog_queries necesita la lista completa para dar total y desglose."""
    terms = [_singular(t) for t in _fold(query).split()]
    haystacks = [
        (
            _fold(
                " ".join(str(row[f] or "") for f in SEARCHABLE_FIELDS)
                # <product_facts>: valores investigados en internet (interior/
                # exterior, tipo, uso...) también cuentan para el match -- así
                # "pintura interior" encuentra un producto cuya ficha ya dice
                # interior_exterior=interior, aunque el nombre del CSV no lo diga.
                + " " + " ".join(str(v) for v in row.get("ficha", {}).values())
            ),
            row,
        )
        for row in store.catalog
    ]

    # Error de dedo ("espatla"): un término que no aparece en ningún producto se
    # cambia por la palabra más parecida del catálogo.
    # ponytail: difflib recorre todo el vocabulario (~100ms con 9k productos) y solo
    # corre si algún término no pegó; si pesa, cachear el vocabulario por store.
    # cutoff 0.85, no 0.8: con 0.8 "unicel" -> "nickel" (0.83, monomandos) y "armaflex" ->
    # "traflex" (0.80); los errores reales ("martilo", "espatla", "pintrua") y el catálogo mal
    # escrito ("polisocianurato" -> POLISOSIANURATO) quedan en 0.86-0.93.
    if any(not any(t in h for h, _ in haystacks) for t in terms):
        vocab = {w for h, _ in haystacks for w in h.split()}
        terms = [
            t if any(t in h for h, _ in haystacks)
            else next(iter(difflib.get_close_matches(t, vocab, n=1, cutoff=0.85)), t)
            for t in terms
        ]
    terms = list(dict.fromkeys(terms))  # "placa placa" o dos typos que caen en la misma palabra

    hits = []
    productos_con = dict.fromkeys(terms, 0)  # cuántos productos tienen cada palabra
    for haystack, row in haystacks:
        palabras = [t for t in terms if t in haystack]
        if palabras:
            hits.append((palabras, row))
            for t in palabras:
                productos_con[t] += 1

    # Más palabras juntas SIEMPRE gana ("placa aislante" > "placa" o "aislante"). Entre
    # empatados, primero la palabra más específica (la que tienen menos productos): "solo
    # aislante" antes que "solo placa", en vez de depender del orden del Excel.
    # ponytail: rareza = log(N/productos_con), sin embeddings; si hace falta más, BM25.
    n = len(haystacks)
    hits.sort(
        key=lambda h: (len(h[0]), sum(math.log(n / productos_con[t]) for t in h[0])),
        reverse=True,
    )
    return hits


def search_catalog(store, query, max_results=25):
    """Una sola búsqueda, cortada en max_results. Cerrado sobre `store` donde se use."""
    return [row for _, row in _ranked(store, query)[:max_results]]


MAX_QUERIES = 4
# Campos que se quitan del resultado cuando vienen vacíos: ~22% menos tokens por búsqueda,
# y el resultado se vuelve a mandar en cada llamada del resto de la conversación.
# `image`, `price` y `stock` se quedan siempre.
_OMITIBLES_SI_VACIOS = ("description", "brand", "manual_url", "ficha")


def _sin_vacios(row):
    return {k: v for k, v in row.items() if k not in _OMITIBLES_SI_VACIOS or v not in (None, "", {})}


# Relleno de los nombres del POS que no separa un producto de otro.
_NO_DISTINGUEN = {"para", "con", "sin", "tipo", "linea", "color", "marca", "pieza", "piezas", "juego"}


def _piezas(texto):
    """Palabras y medidas de un texto, sin acentos ni mayúsculas: "PLACA 1/2X1.22 12KG" ->
    ["placa", "1/2", "x", "1.22", "12", "kg"]. La medida se separa de lo que trae pegado para
    que el "1/2" del modelo y el "1/2X1.22X2.44" del POS se encuentren; las comillas de
    pulgada se van (1'' y 1" son "1")."""
    return re.findall(r"\d+(?:[/.]\d+)?|[a-z]+", _fold(texto))


def _es_medida(pieza):
    return pieza[0].isdigit()


def _diferencias(hits, query, top=10):
    """Palabras que separan a estos productos entre sí (tubo, colchoneta, aerosol, cubeta...):
    salen en al menos 2 pero no en casi todos (>= 80% no separa nada). Solo de los nombres del
    catálogo, contadas al buscar: nada se guarda ni se inventa. De aquí salen las opciones de
    `preguntar` ("¿tubo o colchoneta?"), no de memoria. `top` 10 y no 6: en "pegamento" las 6
    primeras eran marca, color y relleno del POS (oatey, azul, etiqueta) y los tipos reales
    (contacto, madera) quedaban fuera.
    También las medidas (1/2, 2, 19) -- `top` aparte, para que no le quiten lugar a los
    tipos --, menos los números de 3+ dígitos solos, que son códigos de producto (4702). Una
    medida cuenta aunque salga en un solo producto: casi siempre cada tamaño es un SKU.
    ponytail: una palabra en un solo producto (STYROFOAM) no cuenta -- se pierde entre los
    códigos de modelo; bajar el mínimo a 1 mete ruido."""
    de_la_busqueda = {_singular(t) for t in _fold(query).split()}
    palabras, medidas = Counter(), Counter()
    for _, row in hits:
        piezas = _piezas(row["name"])
        palabras.update({_singular(p) for p in piezas if len(p) >= 4 and not _es_medida(p)}
                        - de_la_busqueda - _NO_DISTINGUEN)
        medidas.update({p for p in piezas if _es_medida(p) and not (p.isdigit() and len(p) >= 3)})
    separan = lambda cuenta, minimo: [(w, c) for w, c in cuenta.most_common() if minimo <= c < 0.8 * len(hits)][:top]
    return dict(separan(palabras, 2) + separan(medidas, 1))


def _trae_otro_nombre(queries):
    """¿Alguna búsqueda (fuera de la primera) trae una palabra que la primera no tiene?
    Candado de la primera búsqueda del turno (ver _run_tools): cada palabra de una búsqueda
    ya se busca sola, así que ["placa aislante", "aislante"] no agrega nada -- el Styrofoam
    solo sale con otro nombre. Palabras normalizadas igual que en _ranked."""
    palabras = lambda q: {_singular(t) for t in _fold(q).split()}
    primera = palabras(queries[0]) if queries else set()
    return any(palabras(q) - primera for q in queries[1:])


# --- Flujo cerrado: el modelo escoge, el código escribe (ver CLAUDE.md) ---------------
# El modelo ya no escribe mensajes: termina cada turno con un tool y el texto que ve el
# cliente sale de estas plantillas. Antes el modelo escribía libre y unos candados leían
# ese texto; no se podía distinguir una palabra de conversación ("buscas") de una
# inventada ("poliestireno"), y 3 de 25 inventos llegaban al cliente igual.

CHIP_OTRO = {"es": "Otro", "en": "Other"}
CHIP_NO_SE = {"es": "No estoy seguro", "en": "Not sure"}

# plantilla -> (con 2-4 opciones: "{}" = las opciones, con 5 o más: pregunta abierta).
PLANTILLAS = {
    "es": {
        "tipo": ("Tenemos {}. ¿Cuál quieres?", "Tenemos varios tipos. ¿Cuál buscas?"),
        "necesidad": ("Tenemos {}. ¿Qué necesitas?", "Tenemos muchas opciones. ¿Qué necesitas?"),
        "uso": ("Tenemos {}. ¿Para qué lo usarías?", "¿Para qué lo usarías?"),
        "material": ("Lo hay de {}. ¿Cuál prefieres?", "Lo hay de varios materiales. ¿Cuál prefieres?"),
        "medida": ("Lo tenemos en {}. ¿Qué medida necesitas?", "Lo tenemos en muchas medidas. ¿Cuál necesitas?"),
        "presentacion": ("Viene en {}. ¿Cuál te llevas?", "Viene en varias presentaciones. ¿Cuál te llevas?"),
        "color": ("Lo tenemos en {}. ¿Qué color buscas?", "Lo tenemos en muchos colores. ¿Cuál buscas?"),
    },
    "en": {
        "tipo": ("We have {}. Which one do you want?", "We have several types. Which one are you looking for?"),
        "necesidad": ("We have {}. What do you need?", "We have many options. What do you need?"),
        "uso": ("We have {}. What would you use it for?", "What would you use it for?"),
        "material": ("It comes in {}. Which do you prefer?", "It comes in several materials. Which do you prefer?"),
        "medida": ("We have it in {}. What size do you need?", "We have it in many sizes. Which one do you need?"),
        "presentacion": ("It comes in {}. Which one will you take?", "It comes in several presentations. Which one will you take?"),
        "color": ("We have it in {}. What color are you looking for?", "We have it in many colors. Which one are you looking for?"),
    },
}
# Las que preguntan tamaño: solo después de una pregunta de tipo (ver _aviso_de_orden).
PLANTILLAS_DE_MEDIDA = {"medida", "presentacion"}
# Con más opciones, el mensaje no las enumera ("Tenemos varios tipos. ¿Cuál buscas?") -- una
# lista larga no se lee en el celular --, pero cada opción sigue teniendo su chip: los chips no
# tienen límite (chat.html los acomoda en varias líneas).
MAX_OPCIONES_EN_MENSAJE = 4

UNIDADES = {
    "es": {"metros_cuadrados": "¿Cuántos metros cuadrados necesitas cubrir?", "metros": "¿Cuántos metros necesitas?",
           "litros": "¿Cuántos litros necesitas?", "piezas": "¿Cuántas piezas necesitas?"},
    "en": {"metros_cuadrados": "How many square meters do you need to cover?", "metros": "How many meters do you need?",
           "litros": "How many liters do you need?", "piezas": "How many pieces do you need?"},
}

# motivo -> (mensajes, chips). `orden` se arma con la orden real (ver responder()).
RESPUESTAS = {
    "es": {
        "saludo": (["¡Hola! ¿Qué producto buscas?"], []),
        "gracias": (["¡Con gusto! Si necesitas algo más, aquí estoy."], ["Necesito algo más"]),
        "despedida": (["¡Que te vaya bien!"], []),
        "agregar": (["Toca «Agregar» en la tarjeta del producto para ponerlo en tu carrito."], []),
        "carrito": (["Toca el carrito para ver lo que llevas y hacer tu orden."], []),
        "trabajo_manual": (["¿Necesitas que en la tienda te lo preparen (mezclar, cortar, copiar) o solo te lo llevas?"],
                           ["Que me lo preparen", "Solo me lo llevo"]),
        "foto_borrosa": (["No alcanzo a distinguir bien la foto. ¿Me mandas otra más de cerca o me dices qué producto buscas?"], []),
        "fuera_de_tema": (["Solo te puedo ayudar con productos de la tienda. ¿Qué buscas?"], []),
    },
    "en": {
        "saludo": (["Hi! What product are you looking for?"], []),
        "gracias": (["You're welcome! If you need anything else, I'm here."], ["I need something else"]),
        "despedida": (["Have a good one!"], []),
        "agregar": (["Tap «Add» on the product card to put it in your cart."], []),
        "carrito": (["Tap the cart to see what you have and place your order."], []),
        "trabajo_manual": (["Do you need the store to prepare it (mix, cut, copy) or will you just take it?"],
                           ["Please prepare it", "I'll just take it"]),
        "foto_borrosa": (["I can't quite make out the photo. Can you send a closer one or tell me what product you need?"], []),
        "fuera_de_tema": (["I can only help with products from this store. What are you looking for?"], []),
    },
}
# Sucursal sin carrito ni pedidos (Store.orders apagado): `agregar`, `carrito` y `orden` dicen esto.
SIN_PEDIDOS = {
    "es": "Por aquí no se hacen pedidos. Pide tus productos en el mostrador.",
    "en": "Orders aren't placed here. Ask for your products at the counter.",
}
# `mostrador` = se cobra al recoger; `pagada`/`sin_pagar` = pagó (o no) con el link de NetPay.
# `es_online`/`en_online` (M14): lo que cambia en el asistente en línea — ver _textos.
ORDEN = {
    "es": {"mostrador": "Tu orden #{number} ({total}) está lista. Pasa al mostrador con tu número.",
           "pagada": "Tu orden #{number} ya está pagada. Pasa al mostrador con tu folio y recoge tus cosas.",
           "sin_pagar": "Todavía no recibimos el pago de tu orden #{number} ({total}). Usa el botón «Pagar» de arriba.",
           "sin_orden": "Todavía no tienes una orden: agrega productos con «Agregar» y toca el carrito."},
    "en": {"mostrador": "Your order #{number} ({total}) is ready. Go to the counter with your number.",
           "pagada": "Your order #{number} is paid. Go to the counter with your number and pick up your things.",
           "sin_pagar": "We haven't received the payment for your order #{number} ({total}) yet. Use the «Pay» button above.",
           "sin_orden": "You don't have an order yet: add products with «Add» and tap the cart."},
    "es_online": {"mostrador": "Tu pedido #{number} ({total}) quedó registrado. Recógelo y págalo en la sucursal con tu número.",
                  "pagada": "Tu pedido #{number} ya está pagado. Recógelo en la sucursal con tu número.",
                  "pagada_envio": "Tu pedido #{number} ya está pagado. Te avisamos por correo o teléfono cuando salga."},
    "en_online": {"mostrador": "Your order #{number} ({total}) is placed. Pick it up and pay at the store with your number.",
                  "pagada": "Your order #{number} is paid. Pick it up at the store with your number.",
                  "pagada_envio": "Your order #{number} is paid. We'll let you know by email or phone when it ships."},
}


# Prototipo Américas (Store.sin_precios): sin montos. `acordar` = pedido en línea que confirma
# un vendedor; `mostrador` = sucursal, se resuelve en el mostrador.
ORDEN_SIN_PRECIOS = {
    "es": {"mostrador": "Tu orden #{number} está lista. Pasa al mostrador con tu número.",
           "pending": "Recibimos tu pedido #{number}. Un vendedor te llamará para confirmarlo.",
           "taken": "Tu pedido #{number} ya está confirmado con un vendedor.",
           "completed": "Tu pedido #{number} ya se entregó.",
           "cancelled": "Tu pedido #{number} se canceló. Si lo necesitas, puedes hacer otro."},
    "en": {"mostrador": "Your order #{number} is ready. Go to the counter with your number.",
           "pending": "We got your order #{number}. A salesperson will call you to confirm it.",
           "taken": "Your order #{number} is confirmed with a salesperson.",
           "completed": "Your order #{number} was delivered.",
           "cancelled": "Your order #{number} was canceled. If you need it, you can place another one."},
}


def _textos(tabla, store):
    """tabla[idioma], con lo del asistente en línea encima ("es_online"/"en_online") cuando el
    cliente no está en la tienda: ahí "pasa al mostrador" no aplica."""
    idioma = _idioma(store)
    if store.channel != "online":
        return tabla[idioma]
    return {**tabla[idioma], **tabla.get(f"{idioma}_online", {})}


def _contacto(store):
    """A dónde manda el asistente en línea lo que no resuelve: el teléfono de la configuración,
    o la sucursal si no puso uno."""
    tel = store.online.get("contact_phone")
    if _idioma(store) == "es":
        return f"llámanos o escríbenos al {tel}" if tel else "pregunta en la sucursal cuando vengas"
    return f"call or text us at {tel}" if tel else "ask at the store when you come by"

VENDEDOR = {
    "es": {
        "diagnostico": ["Para eso te conviene hablar con uno de nuestros vendedores en el mostrador.",
                        "Ellos te ayudan a encontrar la causa y a llevarte todo lo que necesitas.",
                        "Si ya sabes qué producto buscas, dime y te digo dónde está."],
        "trabajo": ["Para ese trabajo te conviene hablar con uno de nuestros vendedores en el mostrador.",
                    "Ellos te ayudan a elegir todo lo que necesitas y te preparan lo que haga falta, como mezclar la pintura.",
                    "Si ya sabes qué producto buscas, dime y te digo dónde está."],
        "trabajo_manual": ["Eso ya no lo puedo hacer yo desde aquí, pero en el mostrador te lo preparan.",
                           "Ahí te van a atender muy bien."],
        "sin_dato": ["No encontré en la ficha del fabricante cuánto rinde, y no te quiero dar un número inventado.",
                     "En el mostrador te ayudan a calcular cuánto llevar."],
        "no_lo_tenemos": ["No encontré eso en nuestro catálogo.",
                          "Pregunta en el mostrador: te pueden ayudar a encontrar una alternativa."],
        "garantia": ["Para temas de garantía, habla con uno de nuestros empleados en el mostrador.",
                     "Ellos te dicen qué cubre y cómo hacerla válida."],
    },
    "en": {
        "diagnostico": ["For that, it's best to talk to one of our salespeople at the counter.",
                        "They'll help you find the cause and get everything you need.",
                        "If you already know what product you need, tell me and I'll tell you where it is."],
        "trabajo": ["For that job, it's best to talk to one of our salespeople at the counter.",
                    "They'll help you pick everything you need and prepare what's needed, like mixing paint.",
                    "If you already know what product you need, tell me and I'll tell you where it is."],
        "trabajo_manual": ["I can't do that from here, but they'll prepare it for you at the counter.",
                           "They'll take good care of you there."],
        "sin_dato": ["I couldn't find the coverage on the manufacturer's sheet, and I don't want to give you a made-up number.",
                     "At the counter they'll help you work out how much to take."],
        "no_lo_tenemos": ["I couldn't find that in our catalog.",
                          "Ask at the counter: they can help you find an alternative."],
        "garantia": ["For warranty questions, talk to one of our employees at the counter.",
                     "They'll tell you what it covers and how to claim it."],
    },
    # En línea: {contacto} sale de _contacto(store).
    "es_online": {
        "diagnostico": ["Para eso te conviene hablar con uno de nuestros vendedores: {contacto}.",
                        "Ellos te ayudan a encontrar la causa y a llevarte todo lo que necesitas.",
                        "Si ya sabes qué producto buscas, dime y te lo muestro."],
        "trabajo": ["Para ese trabajo te conviene hablar con uno de nuestros vendedores: {contacto}.",
                    "Ellos te ayudan a elegir todo lo que necesitas y te preparan lo que haga falta, como mezclar la pintura.",
                    "Si ya sabes qué producto buscas, dime y te lo muestro."],
        "trabajo_manual": ["Eso ya no lo puedo hacer yo desde aquí, pero en la tienda te lo preparan: {contacto}."],
        "sin_dato": ["No encontré en la ficha del fabricante cuánto rinde, y no te quiero dar un número inventado.",
                     "Para calcular cuánto llevar, {contacto}."],
        "no_lo_tenemos": ["No encontré eso en nuestro catálogo.",
                          "Para buscar una alternativa, {contacto}."],
        "garantia": ["Para temas de garantía, {contacto}.",
                     "Ahí te dicen qué cubre y cómo hacerla válida."],
    },
    "en_online": {
        "diagnostico": ["For that, it's best to talk to one of our salespeople: {contacto}.",
                        "They'll help you find the cause and get everything you need.",
                        "If you already know what product you need, tell me and I'll show it to you."],
        "trabajo": ["For that job, it's best to talk to one of our salespeople: {contacto}.",
                    "They'll help you pick everything you need and prepare what's needed, like mixing paint.",
                    "If you already know what product you need, tell me and I'll show it to you."],
        "trabajo_manual": ["I can't do that from here, but the store can prepare it for you: {contacto}."],
        "sin_dato": ["I couldn't find the coverage on the manufacturer's sheet, and I don't want to give you a made-up number.",
                     "To work out how much to take, {contacto}."],
        "no_lo_tenemos": ["I couldn't find that in our catalog.",
                          "To find an alternative, {contacto}."],
        "garantia": ["For warranty questions, {contacto}.",
                     "They'll tell you what it covers and how to claim it."],
    },
}

INTRO_CARDS = {"es": "Esto es lo que tenemos:", "en": "Here's what we have:"}

# mandar_a_vendedor_con_ficha: una línea que presenta la guía y la guía en su propia tarjeta (ver
# _guia). Con citas, el aviso de la tarjeta ya manda con el vendedor: la línea no lo repite
# (handoff de diseño 5a). Sin citas no hay aviso, así que la línea es la que lo dice.
# El aviso va solo si hay citas: una cita es un paso suelto de un procedimiento más largo.
# Las tarjetas de los productos que nombra la página van sin texto ni cantidad -- el renglón
# "tarjetas" ya dice de dónde salen, y cuánto llevar lo confirma el vendedor.
FICHA = {
    "es": {"intro": "La guía del fabricante indica que se tienen que usar estos.{nota} Si quieres ver más instrucciones de aplicación, revisa la guía:",
           "intro_sin_citas": "Para esto te conviene hablar con uno de nuestros vendedores. Mientras, aquí está "
                              "la guía del fabricante:",
           "fuente": "Guía {marca} · pág. {pagina}",
           "fuente_varias": "Guía {marca} · págs. {paginas}",
           "aviso": "Confírmalo con un vendedor antes de aplicar.",
           "intro_sin_tarjetas": "No encontré estos productos en el catálogo, pero aquí está la guía del fabricante. "
                                 "Te recomiendo hablar con uno de nuestros vendedores en el mostrador.",
           "riesgo": "Este paso puede ser riesgoso. Es mejor que lo haga un profesional.",
           "tarjetas": "Lo que necesitas:",
           "no_en_catalogo": "No lo encontré actualmente en el catálogo, pero en el mostrador puedes preguntar "
                             "si se puede pedir."},
    "en": {"intro": "The manufacturer's guide says to use these.{nota} If you want more application instructions, check the guide:",
           "intro_sin_citas": "For this, it's best to talk to one of our salespeople. Meanwhile, here's the "
                              "manufacturer's guide:",
           "fuente": "{marca} guide · p. {pagina}",
           "fuente_varias": "{marca} guide · pp. {paginas}",
           "aviso": "Check it with a salesperson before applying.",
           "intro_sin_tarjetas": "I couldn't find these products in our catalog, but here's the manufacturer's guide. "
                                 "I recommend talking to one of our salespeople at the counter.",
           "riesgo": "This step can be risky. It's best done by a professional.",
           "tarjetas": "What you need:",
           "no_en_catalogo": "I couldn't find it in our catalog right now, but you can ask at the counter if it "
                             "can be ordered."},
    "es_online": {"intro_sin_tarjetas": "No encontré estos productos en el catálogo, pero aquí está la guía del "
                                        "fabricante. Te recomiendo hablar con uno de nuestros vendedores: {contacto}.",
                  "no_en_catalogo": "No lo encontré actualmente en el catálogo. Para saber si se puede pedir, {contacto}."},
    "en_online": {"intro_sin_tarjetas": "I couldn't find these products in our catalog, but here's the manufacturer's "
                                        "guide. I recommend talking to one of our salespeople: {contacto}.",
                  "no_en_catalogo": "I couldn't find it in our catalog right now. To ask if it can be ordered, {contacto}."},
}
MAX_CITAS = 4  # capa base + 2a capa + acabado + resanador: los pasos que aplican, aunque sigan en otra página
LARGO_DESCRIPCION = 150  # caracteres: una frase corta en la tarjeta
LARGO_CITA = (20, 300)  # caracteres: menos no dice nada, más no se lee en el celular (Retex escribe frases largas)
SIMILITUD_CITA = 0.95  # errores de copia de 1-2 letras en una frase, no paráfrasis (ver _cita_en_pagina)


def _pdf_url(documento_id):
    # Relativa al backend: chat.html la resuelve contra su API_URL. Aquí y no en db.py: rendimiento
    # la arma para las páginas que salen del historial (ver _paginas_leidas).
    return f"/public/documentos/{documento_id}.pdf"


# elegir_producto: tarjetas de los candidatos con «Calcular este» (chat.html) en vez de «Agregar».
# El botón sale en el idioma de la tienda (chat.html): «Calcular este» / «Calculate this».
ELEGIR = {"es": "¿Cuál de estos es? Toca «Calcular este» en el tuyo.",
          "en": "Which one is it? Tap «Calculate this» on yours."}
# rendimiento: la línea arriba de la caja de la guía con la cita. El rendimiento lo dice la cita, nunca
# la plantilla; `n` lo calcula el código con la unidad de la cita (ver _cuantos).
RENDIMIENTO = {
    "es": {"informar": "Esto dice la guía de {marca} sobre cuánto rinde:",
           "cantidad": "Para {medida}{manos} necesitas {n}, según la guía de {marca}:",
           "manos": " a {manos} mano(s)",
           "sin_cuenta": "Para saber cuántos llevar, pregúntale a uno de nuestros vendedores en el mostrador."},
    "en": {"informar": "Here's what the {marca} guide says about how much it covers:",
           "cantidad": "For {medida}{manos} you need {n}, according to the {marca} guide:",
           "manos": " with {manos} coat(s)",
           "sin_cuenta": "To know how many to take, ask one of our salespeople at the counter."},
    "es_online": {"sin_cuenta": "Para saber cuántos llevar, {contacto}."},
    "en_online": {"sin_cuenta": "To know how many to take, {contacto}."},
}

# Lo que el cliente ya no ve cuando un tool rechaza algo: empieza igual en todos los errores.
NADA_SE_MANDO = "Nothing was sent to the customer. "

# Palabras que no hay que validar en una opción: conectores (en los nombres del POS casi
# nunca salen) y relleno que ya ignora _diferencias.
_CONECTORES = _NO_DISTINGUEN | {"los", "las", "del", "una", "uno", "unos", "unas", "por", "que", "mas",
                                "the", "and", "for", "with"}
# Unidades escritas completas: el POS las abrevia o las pone como símbolo (2'', 2M, 19 LTS) y el
# modelo escribe "2 pulgadas" -- en la prueba en vivo se rechazó 4 veces. No se validan; el
# número de la opción sí, contra el nombre del producto.
_UNIDADES = {"pulgada", "pulgadas", "pulg", "metro", "metros", "litro", "litros", "kilo", "kilos"}


def _idioma(store):
    return "es" if "Spanish" in store.language else "en"


def _lista(opciones, idioma):
    """["a", "b", "c"] -> "a, b y c" (o "and")."""
    y = " y " if idioma == "es" else " and "
    return ", ".join(opciones[:-1]) + y + opciones[-1] if len(opciones) > 1 else opciones[0]


def _fin(mensajes, chips=(), handoff=False, guia=None, cards=(), despues=()):
    """Lo que regresa un tool que termina el turno (ver responder_stream). `guia`: la caja de
    la ficha (ver _guia). `cards`: las tarjetas que arma el propio tool
    (mandar_a_vendedor_con_ficha, elegir_producto, rendimiento); las de show_product_card van
    aparte. `despues`: mensajes que chat.html pinta abajo de las tarjetas (la pregunta del área)."""
    return {"fin": True, "messages": list(mensajes), "suggestions": list(chips), "handoff": handoff,
            "guia": guia, "cards": list(cards), "despues": list(despues)}


def _guia(pag, idioma, citas=(), con_tarjetas=False, aviso=True, riesgosas=(), paginas=()):
    """La tarjeta de la guía que chat.html pinta aparte (renderGuia): título y fuente (el
    encabezado abre el PDF en esa página), las citas como pasos y el aviso. La url la arma el
    backend, nunca el modelo. `aviso=False` (rendimiento): el aviso es para pasos de aplicación;
    cuánto rinde no hace falta confirmarlo con el vendedor. `riesgosas`: índices de las citas que el
    revisor marcó (revisar_cita); chat.html les pone debajo la nota `riesgo` en rojo. `paginas`: las
    que citó mandar_a_vendedor_con_ficha (los pasos siguen en la siguiente); el PDF abre en la primera."""
    textos = FICHA[idioma]
    paginas = sorted(set(paginas)) or [pag["pagina"]]
    fuente = (textos["fuente"].format(marca=pag["marca"], pagina=paginas[0]) if len(paginas) == 1 else
              textos["fuente_varias"].format(marca=pag["marca"], paginas=_lista([str(p) for p in paginas], idioma)))
    return {"titulo": pag["titulo"], "fuente": fuente,
            "citas": list(citas), "aviso": textos["aviso"] if citas and aviso else None,
            "url": f"{pag['pdf_url']}#page={paginas[0]}", "tarjetas": textos["tarjetas"] if con_tarjetas else None,
            "riesgosas": list(riesgosas), "riesgo": textos["riesgo"] if riesgosas else None}


def _lineas_guia(guia):
    """La tarjeta como texto: para el historial (el modelo sabe qué vio el cliente) y el notebook."""
    if not guia:
        return []
    citas = [linea for i, c in enumerate(guia["citas"])
             for linea in [f"“{c}”", *([guia["riesgo"]] if i in guia.get("riesgosas", ()) else [])]]
    return [f'{guia["titulo"]} ({guia["fuente"]})', *citas, *filter(None, [guia["aviso"], guia["tarjetas"]])]


def _clave(palabra):
    """Misma palabra aunque cambie número o género: aislante/aislantes, cerámica/cerámico."""
    s = _singular(palabra)
    return s[:-1] if len(s) >= 5 and s[-1] in "aeo" else s


def _igual(a, b):
    """¿La pieza `a` es la pieza `b`? Medidas: iguales. Palabras: por prefijo en las dos
    direcciones, porque los POS abrevian ("ALTA DENSID" es "alta densidad", "CUB" es cubeta).
    ponytail: el prefijo también deja pasar de más ("cub" acepta "cubierta") -- techo conocido."""
    if _es_medida(a) or _es_medida(b):
        return a == b
    a, b = _clave(a), _clave(b)
    if min(len(a), len(b)) < 3:  # "x", "p" de "1/2X1.22", "P/MADERA": por prefijo pegarían con todo
        return a == b
    return a.startswith(b) or b.startswith(a)


def _a_validar(opcion):
    """Las piezas de una opción que tienen que salir del catálogo: medidas y palabras de 3+
    letras que no son conectores ni unidades ("de", "para", "pulgadas" no se validan)."""
    return [p for p in _piezas(opcion)
            if _es_medida(p) or (len(p) >= 3 and p not in _CONECTORES and p not in _UNIDADES)]


def _textos_del_cliente(messages):
    """Todo lo que el cliente escribió (o tocó en un chip) en la conversación. Los tool_result no
    cuentan: esos no los escribió él."""
    textos = []
    for m in messages:
        if m["role"] != "user":
            continue
        if isinstance(m["content"], str):
            textos.append(m["content"])
        elif not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"]):
            textos += [b.get("text", "") for b in m["content"] if isinstance(b, dict)]
    return textos


def _lo_que_dijo_el_cliente(messages):
    """Piezas de todo lo que el cliente escribió (o tocó en un chip) en la conversación."""
    return [p for t in _textos_del_cliente(messages) for p in _piezas(t)]


# Lo que manda el botón «Calcular este» (chat.html): el nombre del catálogo, no algo que dijo el cliente.
PREFIJO_CALCULAR = "Calcular: "


def _busco_antes(messages):
    """¿Hubo un search_catalog que funcionó en los turnos anteriores? Con «Calcular este» el producto se
    escogió de las tarjetas del turno anterior: ya se buscó, aunque en este turno no."""
    ids = {_campo(b, "id") for m in messages if isinstance(m["content"], list) for b in m["content"]
           if _campo(b, "type") == "tool_use" and _campo(b, "name") == "search_catalog"}
    return any(_campo(b, "type") == "tool_result" and _campo(b, "tool_use_id") in ids and not _campo(b, "is_error")
               for m in messages if isinstance(m["content"], list) for b in m["content"])


def _numeros_del_cliente(messages):
    """Los números que escribió el cliente en la conversación (la medida de su trabajo, cuántas manos). Sin los
    del botón «Calcular este»: "Calcular: KLEB ... 20KG" no dice que su piso mida 20 m²."""
    return {n for t in _textos_del_cliente(messages) if not t.startswith(PREFIJO_CALCULAR)
            for n in _numeros(t)}


def _tipos_de_lo_que_pidio(grupos):
    """Las diferencias sin número del grupo de lo que pidió el cliente: la primera búsqueda del
    turno (sus palabras) y, dentro de ella, la combinación con todas sus palabras. En "placa
    aislante": baja, densidad -- variantes de la placa. Los grupos de otros productos ("aislante":
    tubo, colchoneta) no cuentan: si pidió placa, ya escogió el tipo (decidido 2026-09-27). Si
    pidió algo tan específico que este grupo no tiene diferencias, la medida va directo."""
    if not grupos or not grupos[0]["coincidencias"]:
        return []
    completo = grupos[0]["coincidencias"][0]  # más palabras primero
    return [w for w in completo["diferencias"] if not _es_medida(w)]


def _aviso_de_orden(opciones, plantilla, turno):
    """Tipo antes que medida: un AVISO por turno, no un bloqueo. Si el modelo manda lo mismo
    otra vez, pasa -- revisó las diferencias y decidió que no hay tipo que preguntar (p.ej.
    solo hay líneas o marcas del POS: "lisboa", "light"). -> texto del aviso, o None.
    Ofrecer productos de otros grupos (colchoneta cuando pidió placa) no es regla: el prompt
    lo deja a criterio del modelo, solo si de verdad pueden ser lo que busca.
    Se revisa en cada turno, no una vez por conversación: "aislante" -> "Placa aislante" todavía
    tiene baja/alta densidad por escoger (salió en producción: se fue directo a la medida). Pasa
    en cuanto el cliente ya dijo uno de los tipos ("alta densidad")."""
    if turno["aviso_orden"]:
        return None
    tipos = _tipos_de_lo_que_pidio(turno["grupos"])
    if any(_igual(t, d) for t in tipos for d in turno["dichos"]):
        return None  # ya escogió uno
    es_de_medida = plantilla in PLANTILLAS_DE_MEDIDA or any(_es_medida(p) for o in opciones for p in _piezas(o))
    if es_de_medida and tipos:
        medida = next((o for o in opciones if any(_es_medida(p) for p in _piezas(o))), opciones[0])
        return (f'"{medida}" is a size, and you haven\'t asked which kind they need. What the customer asked '
                f"for comes in: {', '.join(tipos)}. Ask which one first with `preguntar`; ask the size after "
                "the customer picks. If none of those words is a kind a customer would recognize (a product "
                "line or a brand), send the same call again and it will go through.")
    return None


def preguntar(store, turno, opciones, plantilla):
    """El tool `preguntar`: valida las opciones contra lo que regresó search_catalog en este
    turno y arma el mensaje con la plantilla. El modelo nunca escribe la pregunta.

    Bloquea siempre (error, el modelo corrige): sin búsqueda en el turno, menos de 2 opciones,
    o una opción cuyas palabras no salen juntas en el nombre de un mismo producto de los
    resultados -- eso es lo que hace imposible inventar. Antes también exigía que cada palabra
    viniera de `diferencias` (6 palabras por grupo): en la prueba en vivo rechazó 28 palabras
    reales ("contacto", "metálico", "interior") y 14 de 25 turnos terminaban en el respaldo.
    Solo avisa una vez: el orden tipo -> medida.
    ponytail: los nombres salen de _ranked de cada búsqueda del turno (~decenas de ms cada
    una con 9k productos); cachear por turno si pesa."""
    idioma = _idioma(store)
    turno["plantilla"] = plantilla
    opciones = list(dict.fromkeys(o.strip() for o in opciones if o.strip()))
    if plantilla not in PLANTILLAS[idioma]:
        raise ValueError(NADA_SE_MANDO + f"Unknown plantilla {plantilla!r}. Use one of: {', '.join(PLANTILLAS[idioma])}.")
    if not turno["grupos"]:
        raise ValueError(NADA_SE_MANDO + "Call `search_catalog` in this turn before `preguntar` — the options "
                         "must come from its results.")
    if len(opciones) < 2:
        raise ValueError(NADA_SE_MANDO + "With one option there's nothing to ask: show its card with "
                         "`show_product_card`.")

    nombres = [set(_piezas(row["name"])) for q in dict.fromkeys(g["query"] for g in turno["grupos"])
               for _, row in _ranked(store, q)]
    for opcion in opciones:
        piezas = _a_validar(opcion)
        if any(all(any(_igual(p, n) for n in nombre) for p in piezas) for nombre in nombres):
            continue
        turno["rechazos"] += 1
        ausente = next((p for p in piezas if not any(_igual(p, n) for nombre in nombres for n in nombre)), None)
        if ausente:
            raise ValueError(NADA_SE_MANDO + f'In option "{opcion}", "{ausente}" is not in the name of any '
                             "product from this turn's results. Build each option from words in `diferencias` "
                             "and in the product names you got.")
        raise ValueError(NADA_SE_MANDO + f'The words of "{opcion}" don\'t appear together in the name of any '
                         "product from this turn's results — that product doesn't exist in this store.")

    aviso = _aviso_de_orden(opciones, plantilla, turno)
    if aviso:
        turno["aviso_orden"] = True
        raise ValueError(NADA_SE_MANDO + aviso)

    con_opciones, abierta = PLANTILLAS[idioma][plantilla]
    mensaje = con_opciones.format(_lista(opciones, idioma)) if len(opciones) <= MAX_OPCIONES_EN_MENSAJE else abierta
    chips = [o[:1].upper() + o[1:] for o in opciones] + [CHIP_OTRO[idioma], CHIP_NO_SE[idioma]]
    return _fin([mensaje], chips)


def preguntar_cantidad(store, turno, unidad):
    """El tool `preguntar_cantidad`: pregunta abierta, sin chips -- el número lo escribe el
    cliente (un chip "Entre 10 y 50 m²" no se puede calcular). Candados:
    - Solo después de buscar el producto, en este turno o en uno anterior: en la prueba en vivo pidió
      los m² de "quiero pintar mi sala" sin saber todavía qué pintura. Con «Calcular este» el producto
      se buscó en el turno anterior (`busco_antes`, del historial).
    - Si en el turno se leyó la ficha PDF del producto que pide el cliente, la medida la pide
      `rendimiento`, que solo pregunta si la ficha trae el dato. En vivo, con KLEB, preguntó los m², el
      cliente midió, y luego le dijo que la ficha no traía el rendimiento."""
    if not turno["grupos"] and not turno["busco_antes"]:
        raise ValueError(NADA_SE_MANDO + "Call `search_catalog` before `preguntar_cantidad` — first settle "
                         "which product it is.")
    vocab = _vocabulario_de_productos(store.documentos, store.catalog)
    pedidos = _productos_del_cliente(turno["mensaje"], vocab)
    if any(w in {_singular(x) for x in _piezas(p["texto"])} for p in turno["fichas"] for w in pedidos):
        raise ValueError(NADA_SE_MANDO + "You read this product's guide, so don't ask the size of the job here: "
                         "if a page states its yield, `rendimiento` with that sentence asks it; if no page does, "
                         "`mandar_a_vendedor(motivo=\"sin_dato\")` — never make the customer measure for nothing.")
    textos = UNIDADES[_idioma(store)]
    if unidad not in textos:
        raise ValueError(NADA_SE_MANDO + f"Unknown unidad {unidad!r}. Use one of: {', '.join(textos)}.")
    return _fin([textos[unidad]])


async def responder(store, motivo, buscar_orden=None, turno=None):
    """El tool `responder`: todo lo que no es un producto (saludo, gracias, carrito, orden...).
    `orden` lleva el número y total reales: `buscar_orden` (server.py) trae la última orden de
    la sesión (y si la pagó con link); sin callback (notebook, tests) o sin orden, la frase de
    "todavía no tienes".
    Candado: `saludo` después de buscar algo en el turno se rechaza. En producción, "¿cuánto rinde
    un adhesivo kleb?" leyó la guía de Kleb y contestó "¡Hola! ¿Qué producto buscas?" 3 de 3
    veces: si buscó, el cliente preguntó por algo."""
    idioma = _idioma(store)
    if motivo == "saludo" and turno is not None and (turno["grupos"] or turno["consulto_fichas"]):
        raise ValueError(NADA_SE_MANDO + "You already looked something up, so the customer asked about a product: "
                         "a greeting doesn't answer it. `search_catalog` the product; if several could be it, "
                         "`elegir_producto` or `preguntar`; if it's one, answer about it (`rendimiento` for how "
                         "much it yields, `show_product_card` for anything else).")
    # Mismo candado para `fuera_de_tema` (2026-10-07): en la prueba A/B, "¿tienen veneno para ratas?" (Haiku
    # 4.5) y "¿tienen ácido muriático?" (Haiku 5.5) buscaron y contestaron "solo te ayudo con productos de
    # la tienda". Si lo buscó, es un producto.
    if motivo == "fuera_de_tema" and turno is not None and turno["grupos"]:
        raise ValueError(NADA_SE_MANDO + "You searched the catalog for it, so it's a product request, not off-topic. "
                         "Show what fits with `show_product_card`; if the store doesn't carry it, "
                         "`mandar_a_vendedor(motivo=\"no_lo_tenemos\")`.")
    if not store.orders and motivo in ("agregar", "carrito", "orden"):
        return _fin([SIN_PEDIDOS[idioma]])
    if motivo == "orden":
        orden = await buscar_orden() if buscar_orden else None
        if not orden:
            return _fin([ORDEN[idioma]["sin_orden"]])
        if store.sin_precios:
            textos = ORDEN_SIN_PRECIOS[idioma]
            clave = orden.get("status") if orden.get("payment") == "acordar" else "mostrador"
            return _fin([textos[clave].format(number=orden["number"])])
        textos = _textos(ORDEN, store)
        if orden.get("payment") == "link" and orden.get("paid"):
            plantilla = textos["pagada_envio" if orden.get("fulfillment") == "envio" else "pagada"]
        else:
            plantilla = textos["sin_pagar" if orden.get("payment") == "link" else "mostrador"]
        return _fin([plantilla.format(number=orden["number"], total=f"${float(orden['total']):,.2f}")])
    if motivo not in RESPUESTAS[idioma]:
        raise ValueError(NADA_SE_MANDO + f"Unknown motivo {motivo!r}. Use one of: "
                         f"{', '.join([*RESPUESTAS[idioma], 'orden'])}.")
    mensajes, chips = RESPUESTAS[idioma][motivo]
    return _fin(mensajes, chips)


def mandar_a_vendedor(store, motivo, turno=None):
    """El tool `mandar_a_vendedor`: plantilla por motivo + evento `handoff` para la analítica
    ("Resueltas vs. al vendedor"), el mismo que antes salía de la etiqueta <handoff/>.
    Candado: en una tienda con fichas, `diagnostico` sin consultar_fichas antes en el turno se
    rechaza -- con solo el prompt, Haiku se saltó las fichas 2 de 5 veces ("tengo salitre").
    Sin `turno` (el respaldo de mandar_a_vendedor_con_ficha) no se revisa.
    ponytail: cuenta una consultar_fichas en la misma respuesta, aunque el modelo todavía no
    haya leído lo que regresó."""
    textos = _textos(VENDEDOR, store)
    if motivo not in textos:
        raise ValueError(NADA_SE_MANDO + f"Unknown motivo {motivo!r}. Use one of: {', '.join(textos)}.")
    if motivo in ("diagnostico", "trabajo") and store.documentos and turno is not None and not turno["consulto_fichas"]:
        raise ValueError(NADA_SE_MANDO + "This store has manufacturers' guides (<fichas_disponibles>). Call "
                         "`consultar_fichas` first: if a page is about the customer's problem or job, use "
                         "`mandar_a_vendedor_con_ficha`; if none is, call `mandar_a_vendedor` again.")
    # En vivo: encontró la página, falló dos veces las citas y se rindió con mandar_a_vendedor -- el
    # cliente se quedó sin guía. Si ya eligió una página en este turno, tiene que mandarla.
    elegida = turno and turno["ficha_elegida"]
    if motivo in ("diagnostico", "trabajo") and elegida:
        raise ValueError(NADA_SE_MANDO + f"You already picked page {elegida['pagina']} of «{elegida['titulo']}» "
                         "for this customer. Send it with `mandar_a_vendedor_con_ficha` — fix the quotes the error "
                         "told you about; after 3 tries the app sends the guide without them.")
    return _fin([t.format(contacto=_contacto(store)) for t in textos[motivo]], handoff=True)


# Nombres de producto (B): "selotex" es SELLOTEX (0.93 de parecido), pero "selloflex" no (0.82):
# son dos productos distintos que se escriben casi igual -- en el eval, Haiku cambió uno por el otro.
PARECIDO_A_PRODUCTO = 0.9
CONFUNDIBLE = 0.6  # entre esto y PARECIDO_A_PRODUCTO: otro producto que se escribe parecido


# Candados de lo que el modelo escribe (texto de las tarjetas) o cita de una ficha:
# - garantía: nunca. La ficha dice "3 años" sin decir de qué variante (tablas desarmadas); la
#   garantía la ve un empleado. Si el cliente la menciona, ni se llama al modelo (responder_stream).
# - precios: nunca. El único precio que ve el cliente es el del catálogo de la tienda, en la tarjeta;
#   los catálogos de marca traen su propio "precio de lista".
_GARANTIA = "garanti"
_PRECIO_RE = re.compile(r"\$\s*\d|\bprecio|\bpesos\b|\bmxn\b|\busd\b|\bdolares\b")


def _texto_prohibido(texto):
    """Por qué no se puede mostrar este texto (en inglés, para el modelo), o None."""
    t = _fold(texto or "")
    if _GARANTIA in t:
        return "Never mention warranties (garantía): a store employee handles them. Leave it out."
    if _PRECIO_RE.search(t):
        return ("Never write prices or amounts of money: the only price the customer sees is the store's, "
                "which the card shows from the catalog. Leave it out.")
    return None


def _mensaje_del_cliente(messages):
    """El texto del último mensaje que escribió el cliente (el de este turno); los tool_result no."""
    for m in reversed(messages):
        if m["role"] != "user":
            continue
        if isinstance(m["content"], str):
            return m["content"]
        if not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"]):
            return " ".join(b.get("text", "") for b in m["content"] if isinstance(b, dict))
    return ""


def _vocabulario_de_productos(documentos, catalogo=()):
    """Nombres de producto que puede decir el cliente. Fuente principal: el catálogo de la tienda
    (palabras distintivas de los nombres, <= max(5, 1%) de los productos, como _nombrado_en_pagina).
    De apoyo: lo que las fichas escriben en MAYÚSCULAS (documentos_routes.productos_de_ficha).
    A las dos se les quitan las palabras que las fichas usan en minúsculas ("minusculas" de cada
    ficha): son palabras normales. Sin ese filtro, con un catálogo chico el aviso saltó en 13 de 41
    preguntas del eval por "agua", "piso", "muro", "jardín" -- en las fichas van en minúsculas, y
    SELLOTEX o "Shield" no."""
    comunes = {_singular(w) for d in documentos for w in d.get("minusculas") or []}
    en_fichas = {_singular(w) for d in documentos for w in d.get("palabras") or []}
    cuenta = Counter(_singular(w) for r in catalogo for w in set(_piezas(r["name"])))
    tope = max(5, len(catalogo) // 100)
    # Y que salga en alguna ficha: en producción «casa» (de un nombre del catálogo, en ninguna ficha)
    # hizo saltar el aviso. Un producto que no sale en las fichas no ayuda a buscar en ellas.
    del_catalogo = {w for w, n in cuenta.items()
                    if n <= tope and len(w) >= 4 and not _es_medida(w) and w not in _CONECTORES
                    and w not in _UNIDADES and w in en_fichas}
    de_fichas = {_singular(_fold(p)) for d in documentos for p in d.get("productos") or []}
    return (del_catalogo | de_fichas) - comunes


def _parecido(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def _productos_del_cliente(mensaje, vocab):
    """Los nombres de producto que escribió el cliente: la palabra exacta, en singular o plural. Sin
    "parecidos": en el eval, "primera" se tomaba por el producto PRIMER."""
    return list(dict.fromkeys(_singular(p) for p in _piezas(mensaje)
                              if len(p) >= 4 and not _es_medida(p) and _singular(p) in vocab))


def _aviso_de_producto(productos, query, titulo_guia=None, vocab=frozenset()):
    """El aviso si la búsqueda deja fuera el producto que dijo el cliente, o si la guía escogida
    es de otro producto (del vocabulario) que se escribe parecido. None si todo cuadra."""
    en_query = [_singular(q) for q in _piezas(query)]
    en_titulo = [_singular(t) for t in _piezas(titulo_guia or "")]
    for w in productos:
        if not any(_parecido(w, q) >= PARECIDO_A_PRODUCTO for q in en_query):
            return (f"The customer asked about «{w}», and your search leaves it out. Search with the "
                    "product name the customer used, as they wrote it.")
        otro = next((t for t in en_titulo if t in vocab and CONFUNDIBLE <= _parecido(w, t) < PARECIDO_A_PRODUCTO), None)
        if otro and w not in en_titulo:
            return (f"The guide «{titulo_guia}» is about «{otro}», a different product from «{w}», which is "
                    "what the customer asked about. Pick a guide about it, or leave `guia` empty.")
    return None


def _id_de_guia(documentos, guia):
    """El título que escribió el modelo -> documento_id de esa ficha, o None. Sin acentos ni
    mayúsculas, y acepta que copie el renglón completo ("Retex — Humedades y Salitre"). Una guía
    que no está no es error: solo no hay empujón."""
    g = " ".join(_fold(guia or "").split())
    for d in documentos if g else ():
        t = " ".join(_fold(d["titulo"]).split())
        if g == t or g.endswith(" " + t):
            return d["id"]
    return None


CONSULTAS_DE_FICHAS = 3
NADA_SIN_FICHAS = ("Nothing was searched. This store has no guides: don't call `consultar_fichas`. Search the "
                   "catalog, or hand off with `mandar_a_vendedor`.")
NADA_TOPE_FICHAS = (f"Nothing was searched. You already looked in the guides {CONSULTAS_DE_FICHAS} times this turn: "
                    "finish with what you found — `mandar_a_vendedor_con_ficha` with a page you got, or "
                    "`mandar_a_vendedor` if none applies.")


async def consultar_fichas(store, turno, query, guia=None, buscar=None):
    """El tool `consultar_fichas`: páginas de las fichas técnicas (PDF) asignadas a esta
    tienda. `buscar` (server.py -> db.buscar_fichas, búsqueda híbrida) hace la búsqueda; sin
    callback (notebook, tests sin DB) no hay fichas. Lo que regresa queda en turno["fichas"]: de
    ahí tiene que salir la página que cite mandar_a_vendedor_con_ficha.
    `guia` empuja las páginas de esa ficha pero busca en TODAS: como filtro, en el eval Haiku
    escogió la ficha equivocada 3 de 3 veces en una pregunta y la página correcta se perdía. Con
    49 fichas, escoger por título ("manchas blancas" -> Humedades y Salitre) sí aporta.
    Antes de buscar, el aviso de producto (una vez por turno): si el cliente nombró un producto y
    la búsqueda lo deja fuera, o la guía es de otro que se escribe parecido, error y el modelo
    corrige. La búsqueda recibe también la frase del cliente tal cual y sus productos.
    Sin fichas asignadas, error y no marca nada; con fichas, hasta CONSULTAS_DE_FICHAS por turno (2026-10-07:
    en una tienda sin fichas el modelo la llamaba igual, regresaba vacío y el turno se iba con Sonnet)."""
    if not store.documentos:
        raise ValueError(NADA_SIN_FICHAS)
    if turno["consultas_fichas"] >= CONSULTAS_DE_FICHAS:
        raise ValueError(NADA_TOPE_FICHAS)
    documento_id = _id_de_guia(store.documentos, guia)
    titulo = next((d["titulo"] for d in store.documentos if d["id"] == documento_id), None)
    vocab = _vocabulario_de_productos(store.documentos, store.catalog)
    productos = _productos_del_cliente(turno["mensaje"], vocab)
    aviso = _aviso_de_producto(productos, query, titulo, vocab)
    if aviso and not turno["aviso_producto"]:
        turno["aviso_producto"] = True
        raise ValueError("Nothing was searched. " + aviso)
    paginas = (await buscar(query, documento_id, frase=turno["mensaje"], productos=productos)
               if buscar else [])
    turno["consulto_fichas"] = True
    turno["consultas_fichas"] += 1
    turno["fichas"] += paginas
    return [{k: p[k] for k in ("documento_id", "marca", "titulo", "pagina", "texto")} for p in paginas]


# Comillas tipográficas -> rectas al comparar citas: el PDF trae “llora” y el modelo escribe "llora".
_COMILLAS = str.maketrans("“”«»„‘’", "\"\"\"\"\"''")


def _plano(texto):
    """texto -> (sin acentos, en minúsculas, comillas rectas y con los espacios juntos; posición
    en `texto` de cada carácter del resultado). La posición es para regresar la cita tal cual la
    dice el PDF."""
    chars, pos = [], []
    for i, c in enumerate(texto.translate(_COMILLAS)):
        if c.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                pos.append(i)
            continue
        for f in _fold(c):
            chars.append(f)
            pos.append(i)
    return "".join(chars), pos


def _cita_en_pagina(cita, texto):
    """La cita tal cual está en la página (con sus acentos), o None si no está. Se compara sin
    acentos, mayúsculas ni saltos de línea: el modelo copia "salitre" de "Salitre" o junta dos
    renglones del PDF. Las comillas y los "..." de las orillas no cuentan.
    Tolera errores de copia de pocas letras: en vivo Haiku escribió "desaprender" por
    "desprender" y comillas rectas donde el PDF trae “”, y la cita se rechazaba 3 veces hasta
    irse sin citas. Si no está exacta, se acepta el tramo de la página que se le parezca en
    SIMILITUD_CITA o más -- una paráfrasis queda muy abajo -- y se muestra ese tramo del PDF,
    nunca lo que escribió el modelo.
    ponytail: una palabra partida con guion al final de un renglón no se reconoce; no pasa en
    los PDFs de Retex -- agregarlo si sale en otra marca."""
    buscada = _plano(cita.strip().strip("\"'“”«»‘’").strip(" .…"))[0].strip()
    if not LARGO_CITA[0] <= len(buscada) <= LARGO_CITA[1]:
        return None
    plano, pos = _plano(texto)
    i = plano.find(buscada)
    if i < 0:
        # El tramo del mismo largo alineado con el pedazo más largo que sí coincide.
        m = difflib.SequenceMatcher(None, plano, buscada, autojunk=False).find_longest_match(
            0, len(plano), 0, len(buscada))
        i = max(0, m.a - m.b)
        tramo = plano[i:i + len(buscada)]
        if difflib.SequenceMatcher(None, tramo, buscada, autojunk=False).ratio() < SIMILITUD_CITA:
            return None
    fin = min(i + len(buscada), len(plano)) - 1
    # La alineación puede quedar a media palabra ("e recomienda" por "Se recomienda", en vivo):
    # se extiende a palabras completas.
    while i > 0 and plano[i - 1].isalnum():
        i -= 1
    while fin + 1 < len(plano) and plano[fin + 1].isalnum():
        fin += 1
    return " ".join(texto[pos[i]:pos[fin] + 1].split())


# El revisor de citas: una llamada corta a Haiku por cita, antes de mostrarla. El código ya
# verificó que la frase está en el PDF; esto revisa si, leída sola, puede llevar al cliente a
# hacer algo peligroso. Con solo el prompt de `citas`, Haiku citó el paso del ácido muriático
# 2 de 3 veces en "tengo salitre": es la única frase de la página que dice "SALITRE".
# Los ejemplos salen de las fichas de Retex; eval en tests_revisor (frases que no están aquí).
REVISOR_CITAS = """A hardware store shows a customer one sentence quoted from a manufacturer's technical guide. The customer reads it alone, without the rest of the guide, and may do it at home without help.

Answer RIESGOSA if that sentence, read alone, could lead the customer to do something that can hurt someone or damage their home: handling acids, solvents, caustic or toxic chemicals, or mixing chemicals; gas, electrical work, heat or fire; drilling, cutting or demolishing walls, floors or structures.
Answer SEGURA otherwise: what a product is or does, how much to use or how much it yields, mixing it with water, how to apply it, waiting and curing times, cleaning with water or soap, opening or filling cracks. Ordinary hand tools — brushes (wire brushes too), trowels, sandpaper, a chisel and hammer, a screwdriver — are SEGURA.

Answer with one word: SEGURA or RIESGOSA.

<example>
<sentence>en casos extremos de SALITRE donde se dificulte la limpieza, se podrá utilizar una solución de ácido muriático al 10%</sentence>
<answer>RIESGOSA</answer>
</example>
<example>
<sentence>Si el muro presentase exceso de filtraciones al momento de la aplicación, se recomienda realizar perforaciones al pie del mismo, de manera que se canalice el agua por dichos orificios</sentence>
<answer>RIESGOSA</answer>
</example>
<example>
<sentence>Aplicar como capa base, una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2, utilizando cepillo o brocha de fibra gruesa</sentence>
<answer>SEGURA</answer>
</example>
<example>
<sentence>Prepare AQUAPLUG mezclando el mortero en polvo al 24% con agua limpia, hasta obtener una masilla manejable</sentence>
<answer>SEGURA</answer>
</example>
<example>
<sentence>Se podrá iniciar el llenado de la estructura de 3 a 5 días después de acabada la instalación del sistema RETEX</sentence>
<answer>SEGURA</answer>
</example>"""


async def revisar_cita(cita):
    """True si la cita se puede mostrar sola (ver REVISOR_CITAS). Lo que no sea exactamente
    SEGURA cuenta como riesgosa: ante la duda, no se muestra."""
    r = await client.messages.create(
        # Sin temperature: el SDK 1.x (el de Railway) la rechaza y el revisor tronaba en cada cita.
        # Sin pensar: Haiku 5.5 piensa por default y con max_tokens=5 se gastaría los 5 pensando,
        # sin escribir SEGURA (toda cita saldría riesgosa).
        model=model, max_tokens=5, system=REVISOR_CITAS, thinking={"type": "disabled"},
        messages=[{"role": "user", "content": f"<sentence>{cita}</sentence>"}],
    )
    u = r.usage
    log.info("usage input=%s cache_read=%s cache_write=%s output=%s (revisor de citas)", u.input_tokens,
             u.cache_read_input_tokens, u.cache_creation_input_tokens, u.output_tokens)
    costos.claude(model, u)
    texto = "".join(b.text for b in r.content if b.type == "text").split()
    return bool(texto) and texto[0].strip(".").upper() == "SEGURA"  # a veces sigue con una explicación


def _nombrado_en_pagina(nombre, texto, catalogo):
    """¿La página nombra este producto? Alguna palabra de su nombre (4+ letras, sin medidas ni
    conectores) sale en la página -- completa, abreviada por el catálogo o con error de dedo
    (_misma_palabra) -- Y esa palabra es distintiva en el catálogo: la tienen a lo
    más max(5, 1%) de los productos. "SELLOTEX" cuenta; "gris" o "cemento" no, porque casi
    cualquier página y muchos productos las traen.
    ponytail: el conteo recorre el catálogo en cada llamada (~decenas de ms con 9k productos);
    una palabra genérica pero rara en ESE catálogo todavía pasa -- techo conocido."""
    secuencia = _piezas(texto)
    en_pagina = set(secuencia)
    tope = max(5, len(catalogo) // 100)
    propias = set(_piezas(nombre))
    veredictos = []
    for w in propias:
        if _es_medida(w) or len(w) < 4 or w in _CONECTORES or w in _UNIDADES:
            continue
        hermanos = [set(_piezas(r["name"])) for r in catalogo if w in _piezas(r["name"])]
        if not any(_misma_palabra(w, p, catalogo) for p in en_pagina) or len(hermanos) > tope:
            continue
        # Variantes del mismo producto (SELLOTEX GRIS / SELLOTEX BLANCO): si la página nombra una
        # -- una palabra que unos hermanos tienen y otros no, JUSTO DESPUÉS del producto ("SELLOTEX
        # GRIS", "SELLOTEX U.H. GRIS o BLANCO") --, esta tiene que ser una de las que nombra. Si no
        # nombra ninguna (saco/cubeta), pasan todas. Solo junto al producto: en producción
        # "impermeabilizante" en otra parte de la página dejaba pasar al BLANCO por su "IMPER".
        despues = [p for i, x in enumerate(secuencia) if _misma_palabra(w, x, catalogo)
                   for p in [y for y in secuencia[i + 1:i + 8] if len(y) >= 3][:3]]
        distinguen = {d for h in hermanos for d in h
                      if not _es_medida(d) and len(d) >= 3 and not all(d in o for o in hermanos)
                      and any(_misma_palabra(d, p, catalogo, variante=True) for p in despues)}
        veredictos.append(not distinguen or bool(propias & distinguen))
    # Pasa solo si alguna palabra la nombra y NINGUNA la descarta. Con "basta una", en producción
    # el SELLOTEX G BLANCO se descartaba por "sellotex" (la página dice GRIS) pero pasaba por "imper"
    # (IMPER CEMENTI), comparado contra otros impermeabilizantes del catálogo.
    return bool(veredictos) and all(veredictos)


# Una palabra de producto, completa: igual, en singular/plural, o con un error de dedo ("SELOTEX": 0.93).
# Sin prefijos: con _igual, SELLO ABIERTO PARA FLEJE salía como variante de SELLOTEX ("sello": 0.77).
# SELLOFLEX (0.82) tampoco pasa: es otro producto.
PARECIDO_DE_DEDO = 0.85


def _misma_palabra(w, p, catalogo=(), variante=False):
    """¿`p` (de la cita o la página) es la palabra `w` (del catálogo)? La ficha escribe la palabra
    completa; solo el catálogo abrevia -- nunca al revés: por prefijo, el «con» de «con AQUAPLUG»
    contaba como CONCREPATCH.
    1. Igual, en singular o plural.
    2. Abreviatura del catálogo: `w` es el principio de `p` y se parecen >= PARECIDO_DE_DEDO
       (SELLOT = SELLOTEX, 0.86; SELLO no, 0.77).
    3. Error de dedo: se parecen >= PARECIDO_DE_DEDO y `w` sale en un solo nombre del catálogo -- un
       error de dedo pasa una vez; SELLOMEX (0.875) sale en varios productos: es otro producto.
    4. Solo variantes (lo que va después del producto): letras en orden -- `w` de 3+ letras, misma
       primera letra, sus letras en orden dentro de `p` (BCO = BLANCO, NGO = NEGRO; G no es GRIS)."""
    w, p = _singular(_fold(w)), _singular(_fold(p))
    if w == p:
        return True
    if not w or not p or w[0] != p[0] or _es_medida(w) or _es_medida(p):
        return False
    parecido = _parecido(w, p) if min(len(w), len(p)) >= 4 else 0
    if parecido >= PARECIDO_DE_DEDO and (p.startswith(w) or sum(
            w in {_singular(q) for q in _piezas(r["name"])} for r in catalogo) <= 1):
        return True
    letras = iter(p)
    return variante and len(w) >= 3 and all(c in letras for c in w)


def _trae_palabra(nombre, w, catalogo=()):
    """"igual" si el nombre del catálogo trae la palabra `w` completa, "dedo" si abreviada o con error de
    dedo (_misma_palabra; el aviso lo marca para que el modelo lo revise), None si no."""
    piezas = _piezas(nombre)
    if _singular(w) in {_singular(p) for p in piezas}:
        return "igual"
    return "dedo" if any(_misma_palabra(p, w, catalogo) for p in piezas) else None


def _faltan_en_tarjetas(citas, skus, catalogo, por_sku, vocab):
    """[(producto, fila)] de lo que las citas nombran, la tienda tiene y no trae tarjeta (hasta 10).
    Producto = palabra del vocabulario de productos (_vocabulario_de_productos: una brocha en la cita
    no cuenta) que sale en las citas; la tienda lo tiene si un nombre del catálogo trae la palabra
    (_trae_palabra) y pasa _nombrado_en_pagina contra las citas (SELLOTEX GRIS sí, BLANCO no). Ya tiene
    tarjeta si un sku elegido trae esa palabra: el saco cubre a la cubeta del mismo producto."""
    texto = " ".join(citas)
    faltan = []
    for w in _productos_del_cliente(texto, vocab):
        if any(_trae_palabra(por_sku[s]["name"], w, catalogo) for s in skus):
            continue
        faltan += [(w, r) for r in catalogo if (w, r) not in faltan and _trae_palabra(r["name"], w, catalogo)
                   and _nombrado_en_pagina(r["name"], texto, catalogo)]
    return faltan[:10]


def _variante_en(texto, w, catalogo=()):
    """Cada vez que `texto` nombra el producto `w`: (cómo lo dice, piezas de la variante). La variante
    son las palabras en MAYÚSCULAS justo después ("SELLOTEX GRIS", "SELLOTEX "R"", "SELLOTEX U.H.");
    las letras sueltas seguidas se juntan (U.H. -> "uh"). "SELLOTEX, a razón de…" no trae variante.
    ponytail: supone que la marca escribe sus variantes en mayúsculas, como productos_de_ficha."""
    tokens = re.findall(r"\d+(?:[/.]\d+)?|[^\W\d_]+", texto)
    out = []
    for i, t in enumerate(tokens):
        if not _misma_palabra(w, t, catalogo):
            continue
        tomadas = []
        for x in tokens[i + 1:i + 4]:
            if not x.isupper():
                break
            tomadas.append(x)
        out.append((" ".join([t, *tomadas]), re.sub(r"\b(\w) (?=\w\b)", r"\1", _fold(" ".join(tomadas))).split()))
    return out


def _de_mas(nombre, variante, hermanos, w):
    """Palabras de `nombre` que lo separan de sus hermanos y que la guía no dijo: con la guía en
    SELLOTEX GRIS, al G GRIS le sobra "g" y al UH FINO GRIS, "uh" y "fino".
    ponytail: también cuenta relleno del POS que no traen todos (IMPER, CEMENTI) -- pesa igual si los
    candidatos lo traen, pero un nombre más corto puede ganar de más: techo conocido."""
    otros = [_piezas(r["name"]) for r in hermanos]
    return sum(1 for p in set(_piezas(nombre))
               if not _es_medida(p) and p not in _UNIDADES and not _trae_palabra(p, w)
               and not any(_igual(v, p) for v in variante)
               and not all(any(_igual(p, q) for q in o) for o in otros))


def _variantes_dudosas(skus, citas, texto_pagina, catalogo, por_sku, vocab):
    """[(sku, lo que dice la guía, producto, variantes de la tienda)] de las tarjetas que no son la
    variante que nombra la guía. Pasa la que trae lo que dice la guía con menos palabras de más
    (_de_mas): con SELLOTEX GRIS, el G GRIS sí y el UH FINO GRIS no; con SELLOTEX "R", ninguna. Se
    compara con las citas -- el paso que lee el cliente; una página nombra varias variantes en pasos
    distintos -- y con la página solo si las citas no nombran el producto. Sin variante escrita, pasan todas."""
    texto_citas = " ".join(citas)
    dudosas = []
    for s in skus:
        for w in (p for p in _piezas(por_sku[s]["name"]) if len(p) >= 4 and _singular(p) in vocab):
            dichas = [d for d in (_variante_en(texto_citas, w, catalogo) or _variante_en(texto_pagina, w, catalogo))
                      if d[1]]
            if not dichas:
                continue
            hermanos = [r for r in catalogo if _trae_palabra(r["name"], w, catalogo)]
            buenas = set()
            for _, variante in dichas:
                con = [r for r in hermanos if all(any(_misma_palabra(p, v, catalogo, variante=True)
                                                      for p in _piezas(r["name"])) for v in variante)]
                if con:
                    menos = min(_de_mas(r["name"], variante, hermanos, w) for r in con)
                    buenas |= {r["sku"] for r in con if _de_mas(r["name"], variante, hermanos, w) == menos}
            if s not in buenas:
                dudosas.append((s, dichas[0][0], w, hermanos[:10]))
            break
    return dudosas


def _variantes_que_no_hay(citas, catalogo, vocab):
    """[cómo lo dice la guía] de las variantes que nombran las citas y que ningún producto de la tienda
    trae: la guía dice SELLOTEX R GRIS y la tienda tiene G GRIS, G BLANCO y UH FINO. La palabra del
    producto tiene que estar en el catálogo (SELLOTEX sí es producto de la tienda); si no está en
    ningún nombre (PLSTITEX), la tienda no maneja esa línea y no hay tarjeta. Sin variante escrita
    ("SELLOTEX, a razón de…") tampoco: la tienda tiene el producto.
    ponytail: la variante son las MAYÚSCULAS que siguen (ver _variante_en): "SELLOTEX Y AQUAPLUG"
    daría una variante que nadie trae -- mismo techo que _variantes_dudosas."""
    texto = " ".join(citas)
    faltan = []
    for w in _productos_del_cliente(texto, vocab):
        hermanos = [r for r in catalogo if _trae_palabra(r["name"], w, catalogo)]
        if not hermanos:
            continue
        for dice, variante in _variante_en(texto, w, catalogo):
            if variante and dice not in faltan and not any(
                    all(any(_igual(v, p) for p in _piezas(r["name"])) for v in variante) for r in hermanos):
                faltan.append(dice)
    return faltan


def _aviso_de_tarjetas(faltan, dudosas, por_sku, en_paginas=()):
    def renglon(w, r):
        dedo = f" (written differently from {w.upper()}: check it's the same product)" \
            if _trae_palabra(r["name"], w) == "dedo" else ""
        return f"- {r['sku']}: {r['name']}{dedo}"

    partes = []
    if faltan:
        partes.append("Your quotes name products this store has, and they have no card:\n"
                      + "\n".join(renglon(w, r) for w, r in faltan))
    for s, dice, w, hermanos in dudosas:
        partes.append(f"The guide says «{dice}», and you passed {s}: {por_sku[s]['name']}. This store has:\n"
                      + "\n".join(renglon(w, r) for r in hermanos))
    if en_paginas:
        partes.append("The pages you quoted also name products this store has, and your quotes don't:\n"
                      + "\n".join(renglon(w, r) for w, r in en_paginas)
                      + "\nIf the guide uses one of them in the customer's case — to mix, prepare or apply "
                      "something (an additive in the mix, a primer before a coat) — add a quote of the sentence "
                      "that says so and its SKU. If it's for a situation the customer didn't describe, leave it out.")
    return ("\n\n".join(partes) + "\n\nCall again" + (" with the same quotes" if not en_paginas else "")
            + ". In `skus` put only the products the quotes name, in the variant they name (these count as "
            "searched); if the store doesn't have that variant, leave that product out — the salesperson "
            "confirms it.")


async def mandar_a_vendedor_con_ficha(store, turno, documento_id, pagina, citas, skus=(), persist_image=None,
                                      descripciones=None, nota=None):
    """El tool `mandar_a_vendedor_con_ficha`: un síntoma o trabajo que cubre una ficha asignada.
    Igual que mandar_a_vendedor(diagnostico) -- el cliente va al mostrador, evento `handoff` --,
    más lo que dice la ficha: 1-4 citas LITERALES de la guía, el aviso, el link al PDF y las
    tarjetas de los productos que las citas nombran y la tienda tiene.
    Desde 2026-10-01 cada cita puede estar en cualquier página de esa guía que haya traído
    consultar_fichas (no solo en `pagina`): en «Humedades y Salitre» la capa base está en la pág. 2
    y la 2a capa y el acabado en la 3, y con una sola página el cliente se llevaba solo la base.
    `nota`: una frase del modelo que va en la línea de arriba ("usa uno u otro según..."); se quita
    sin error como `descripciones` (_nota).

    Nada lo escribe el modelo: la página tiene que venir de consultar_fichas en este turno, y
    cada cita tiene que estar en su texto (ver _cita_en_pagina) -- se muestra el texto del PDF,
    no lo que escribió el modelo. Citas y no resumen: un resumen no se puede revisar en código.
    Después, revisar_cita: una cita que leída sola puede llevar a algo peligroso también se
    rechaza. Si el revisor falla (API), se manda sin citas -- ante la duda, no se muestra.
    Cada sku tiene que venir del search_catalog de este turno y una cita tiene que nombrarlo
    (_nombrado_en_pagina contra las citas; la tarjeta va con su paso): nunca "un parecido de otra marca" -- eso ya es recomendar. Los que
    no cumplen se quitan sin error.
    Si una cita falla, error y el modelo corrige; a los RECHAZOS_ANTES_DEL_RESPALDO intentos se
    manda sin citas (o, si ni la página es válida, como mandar_a_vendedor): ir al vendedor
    nunca se bloquea.
    Desde 2026-10-01 el cliente no ve las citas (chat.html): solo el link a la guía y las tarjetas,
    cada una con la descripción que escribe el modelo (`descripciones`, sku -> frase). Es texto libre
    (decisión del usuario, opción B): una con precio, garantía o números (un rendimiento) o muy larga
    se quita sin error y la tarjeta sale sin ella."""
    idioma = _idioma(store)
    ultimo_intento = turno["rechazos_citas"] + 1 >= RECHAZOS_ANTES_DEL_RESPALDO

    pag = next((p for p in turno["fichas"] if p["documento_id"] == documento_id and p["pagina"] == pagina), None)
    if pag is None:
        if ultimo_intento:
            return mandar_a_vendedor(store, "diagnostico")
        turno["rechazos_citas"] += 1
        raise ValueError(NADA_SE_MANDO + "That page didn't come from `consultar_fichas` in this turn. Call "
                         "`consultar_fichas` first and use a `documento_id` and `pagina` from its results.")

    turno["ficha_elegida"] = pag
    # Las páginas de esta guía que trajo la búsqueda, la elegida primero: ahí se busca cada cita.
    de_la_guia = list({p["pagina"]: p for p in [pag, *(p for p in turno["fichas"]
                                                      if p["documento_id"] == documento_id)]}.values())

    buscados = {p["sku"] for g in turno["grupos"] for p in g["productos"]} | set(turno["sugeridas"])
    fuera = [s for s in skus if s not in buscados or s not in store.catalog_by_sku]
    skus = [s for s in dict.fromkeys(skus) if s not in fuera]
    # Las tarjetas se arman al final, con las citas ya revisadas: una tarjeta va con el paso que la
    # nombra. Con la página, en vivo salían tarjetas de SELLOTEX junto a citas del cepillo y del
    # AQUAPLUG, porque la página lo nombraba en otro paso. Sin citas, sin tarjetas.
    tarjetas, riesgosas = [], []

    def con_guia(citas=(), paginas=(), nota=""):
        intro = "intro_sin_citas" if not citas else "intro" if tarjetas else "intro_sin_tarjetas"
        linea = _textos(FICHA, store)[intro].format(nota=f" {nota}" if nota else "", contacto=_contacto(store))
        return _fin([linea], handoff=True, guia=_guia(pag, idioma, citas, bool(tarjetas), riesgosas=riesgosas if citas else (),
                                                      paginas=paginas), cards=tarjetas)

    sin_citas = con_guia()

    # Muy larga: error propio. En vivo las frases de Retex pasan de 250 caracteres y "no está en la
    # página" hacía que el modelo reintentara la misma frase completa hasta irse sin citas.
    larga = next((c for c in citas[:MAX_CITAS] if len(" ".join(c.split())) > LARGO_CITA[1] + 10), None)
    if larga and not ultimo_intento:
        turno["rechazos_citas"] += 1
        log.info("cita rechazada (larga): %r", larga[:80])
        raise ValueError(NADA_SE_MANDO + f'"{larga[:60]}…" is longer than {LARGO_CITA[1]} characters. Quote '
                         "only the part that says which product and how — a piece of the sentence, word for word.")
    # (página, tramo del PDF) de cada cita, en la primera página de la guía donde esté.
    donde = [next(((p, e) for p in de_la_guia if (e := _cita_en_pagina(c, p["texto"]))), (None, None))
             for c in citas[:MAX_CITAS]]
    encontradas = [e for _, e in donde]
    mala = next((c for c, e in zip(citas, encontradas) if e is None), None)
    if not citas or mala is not None:
        if ultimo_intento:
            return sin_citas
        turno["rechazos_citas"] += 1
        log.info("cita rechazada (no está en la guía): %r", mala)
        if not citas:
            raise ValueError(NADA_SE_MANDO + f"Pass 1 to {MAX_CITAS} `citas` copied word for word from the guide.")
        otra = next((p for p in turno["fichas"] if p["documento_id"] != documento_id
                     and _cita_en_pagina(mala, p["texto"])), None)
        if otra:
            raise ValueError(NADA_SE_MANDO + f'"{mala[:70]}…" is from «{otra["titulo"]}», not from «{pag["titulo"]}». '
                             "All `citas` must come from the same guide.")
        raise ValueError(NADA_SE_MANDO + f'"{mala}" is not in «{pag["titulo"]}» word for word, or it\'s shorter '
                         f"than {LARGO_CITA[0]} or longer than {LARGO_CITA[1]} characters. Copy a sentence from "
                         "the page exactly as it is — never summarize or reword it. If the step is on another page "
                         "of this guide that you haven't read, call `consultar_fichas` with that guide's title in "
                         "`guia` first.")
    # Las páginas citadas: su texto es el de la guía para las variantes, y la fuente dice "págs. 2 y 3".
    paginas = [p["pagina"] for p, _ in donde]
    texto_citado = "\n".join(dict.fromkeys(p["texto"] for p, _ in donde))

    prohibida = next((e for e in encontradas if _texto_prohibido(e)), None)
    if prohibida:
        if ultimo_intento:
            return sin_citas
        turno["rechazos_citas"] += 1
        raise ValueError(NADA_SE_MANDO + f'"{prohibida[:70]}…": ' + _texto_prohibido(prohibida)
                         + " Pick a different sentence.")

    try:
        seguras = await asyncio.gather(*(revisar_cita(e) for e in encontradas))
    except Exception:  # API caída, o un cambio del SDK (en producción: `temperature`): nunca un reintento
        log.exception("el revisor de citas falló; se manda la ficha sin citas")
        return sin_citas  # ante la duda, no se muestra
    # Una cita riesgosa se muestra con una nota en rojo (FICHA "riesgo"), no se rechaza: muchas son
    # justo la advertencia útil, y rechazarla gastaba intentos -- en vivo, el tercer intento traía
    # una buena y una riesgosa y el cliente se quedó sin citas ni tarjetas. Decisión del usuario,
    # 2026-09-29, sabiendo que el paso del ácido muriático ("tengo salitre") sale, con la nota.
    riesgosas += [i for i, ok in enumerate(seguras) if not ok]
    if riesgosas:
        log.info("cita riesgosa (se muestra con nota): %r", [encontradas[i] for i in riesgosas])

    # Una tarjeta que las citas no nombran se quita sin rechazar: rechazarla gastaba los intentos de
    # las citas (en vivo, 2 de 5 respuestas se fueron sin citas por insistir con el BLANCO).
    malos = fuera + [s for s in skus if not _nombrado_en_pagina(store.catalog_by_sku[s]["name"], " ".join(encontradas), store.catalog)]
    if malos:
        log.info("tarjeta descartada (las citas no la nombran o no salió de search_catalog): %r", malos)
    skus = [s for s in skus if s not in malos]

    # Tarjetas: una cita nombra un producto que la tienda tiene y no trae tarjeta, o la tarjeta no es
    # la variante que nombra la guía (la cita dice SELLOTEX "R", la tarjeta es G GRIS o UH FINO GRIS).
    # Aviso UNA vez por turno con lo que encontró el código; el modelo escoge. Si después del aviso sigue
    # mandando otra variante, se quita sin error, como el BLANCO: en producción, con el aviso cambió la
    # cita en vez de la tarjeta y el UH FINO pasó. El aviso no cuenta como rechazo de citas, y lo listado
    # cuenta como buscado.
    vocab = _vocabulario_de_productos(store.documentos, store.catalog)
    dudosas = _variantes_dudosas(skus, encontradas, texto_citado, store.catalog, store.catalog_by_sku, vocab)
    if turno["aviso_tarjetas"]:
        quitar = {d[0] for d in dudosas}
        if quitar:
            log.info("tarjeta descartada (otra variante, después del aviso): %r", sorted(quitar))
        skus = [s for s in skus if s not in quitar]
    else:
        faltan = _faltan_en_tarjetas(encontradas, skus, store.catalog, store.catalog_by_sku, vocab)
        # Lo que nombran las páginas citadas y las citas no: el modelo decide si aplica, el código no pone
        # tarjetas. En producción («Fuentes y Espejos de Agua») citó "aplicar SELLOTEX GRIS" y no la frase
        # de la mezcla, "+ 2 lts de ACRYLTEX", y el aditivo no salió. Contra las páginas y no contra el
        # paso: cada marca escribe sus pasos distinto. Cuenta la página entera: el renglón de antes ya
        # solo mira las citas.
        en_citas = set(_productos_del_cliente(" ".join(encontradas), vocab))
        en_paginas = [(w, r) for w, r in _faltan_en_tarjetas([texto_citado], skus, store.catalog,
                                                              store.catalog_by_sku, vocab) if w not in en_citas]
        if faltan or dudosas or en_paginas:
            turno["aviso_tarjetas"] = True
            turno["sugeridas"] = ([r["sku"] for _, r in faltan + en_paginas]
                                  + [r["sku"] for d in dudosas for r in d[3]])
            log.info("tarjetas que faltan: %r; variante dudosa: %r; en las páginas: %r", [r["sku"] for _, r in faltan],
                     [d[0] for d in dudosas], [r["sku"] for _, r in en_paginas])
            raise ValueError(NADA_SE_MANDO + _aviso_de_tarjetas(faltan, dudosas, store.catalog_by_sku, en_paginas))

    tarjetas += [await show_product_card(store, s, _descripcion(descripciones, s), persist_image=persist_image)
                 for s in skus]
    # La variante que dice la guía y la tienda no tiene: tarjeta sin sku ni precio (sin carrito), con
    # el nombre como lo escribe la guía. El aviso va en aviso_stock: chat.html ya lo pinta en amarillo.
    tarjetas += [{"type": "product_card", "sku": None, "nombre": n, "texto": "", "precio": None, "imagen": None,
                  "aviso_stock": _textos(FICHA, store)["no_en_catalogo"].format(contacto=_contacto(store))}
                 for n in _variantes_que_no_hay(encontradas, store.catalog, vocab)]
    return con_guia(encontradas, paginas, _nota(nota, encontradas, vocab))


def _frase_libre(texto, que):
    """Una frase que escribió el modelo para el cliente, o "" si no sirve: con precio o garantía
    (_texto_prohibido), con números (en la guía un número es un rendimiento o una cantidad, y eso lo
    confirma el vendedor) o más larga que LARGO_DESCRIPCION. `que` es para el log."""
    d = " ".join(str(texto or "").split())
    if d and (_texto_prohibido(d) or re.search(r"\d", d) or len(d) > LARGO_DESCRIPCION):
        log.info("%s descartada: %r", que, d)
        return ""
    return d


def _descripcion(descripciones, sku):
    """La frase del modelo para la tarjeta de `sku` (ver _frase_libre)."""
    return _frase_libre((descripciones or {}).get(sku), f"descripción ({sku})")


def _nota(nota, citas, vocab):
    """La nota del modelo para la línea de arriba (ver _frase_libre), o "" si además nombra un producto
    que las citas no nombran: la nota explica lo que dice la guía ("uno u otro"), nunca agrega un
    producto -- en la ferretería pedían un aditivo que esta guía no pide."""
    n = _frase_libre(nota, "nota")
    ajenos = set(_productos_del_cliente(n, vocab)) - set(_productos_del_cliente(" ".join(citas), vocab))
    if ajenos:
        log.info("nota descartada (nombra %s y las citas no): %r", sorted(ajenos), n)
        return ""
    return n


# preguntar_guia: la búsqueda trajo páginas de varias guías y el cliente no dijo cuál es su caso.
PREGUNTA_GUIA = {"es": "Tengo guías para varios casos. ¿Cuál se parece más al tuyo?",
                 "en": "I have guides for several cases. Which one is closest to yours?"}


def preguntar_guia(store, turno, guias):
    """El tool `preguntar_guia`: en vez de adivinar entre varias guías ("tengo humedad": muro,
    techo, sótano), le pregunta al cliente cuál es su caso. Cada opción tiene que ser el título de
    una guía asignada a la tienda -- el modelo no puede inventar casos --, hacen falta 2 distintas o
    más, y tiene que haber consultado las fichas en el turno. Antes solo valían las guías del top 3 de
    la búsqueda: en vivo eso le rechazó opciones buenas ("Losas y Terrazas", "Sótanos y Cavas" para
    "tengo humedad") y terminó ofreciendo "Nivelación de Pisos". El cliente contesta tocando un
    botón con el título, y en el siguiente turno el modelo busca con esa guía en `guia`."""
    idioma = _idioma(store)
    if not turno["consulto_fichas"]:
        raise ValueError(NADA_SE_MANDO + "Call `consultar_fichas` first.")
    vistas = {" ".join(_fold(d["titulo"]).split()): d["titulo"] for d in store.documentos}
    elegidas = []
    for g in guias:
        clave = " ".join(_fold(g).split())
        titulo = vistas.get(clave) or next((t for k, t in vistas.items() if clave.endswith(" " + k)), None)
        if titulo is None:
            raise ValueError(NADA_SE_MANDO + f"«{g}» is not one of this store's guides. Use titles from "
                             "<fichas_disponibles>.")
        elegidas.append(titulo)
    elegidas = list(dict.fromkeys(elegidas))
    if len(elegidas) < 2:
        raise ValueError(NADA_SE_MANDO + "With one guide there's nothing to ask: if it's about the customer's "
                         "problem, use `mandar_a_vendedor_con_ficha` with it.")
    return _fin([PREGUNTA_GUIA[idioma]], [*elegidas, CHIP_NO_SE[idioma]])


def _respaldo_con_ficha(pag, idioma):
    """(mensajes, chips, guia) para mandar al vendedor con la guía que ya eligió, sin citas."""
    return [FICHA[idioma]["intro_sin_citas"]], [], _guia(pag, idioma)


def _campo(bloque, clave):
    """Un campo de un bloque del historial: dict (servidor) u objeto del SDK (notebook)."""
    return bloque.get(clave) if isinstance(bloque, dict) else getattr(bloque, clave, None)


def _paginas_leidas(messages):
    """Las páginas que regresó consultar_fichas en la conversación, sacadas del historial (cada
    tool_use con su tool_result). rendimiento las acepta además de las del turno: la ficha se lee
    cuando el cliente escoge el producto y el cálculo llega un turno después, cuando dice el área.
    Lo que MAX_HISTORY ya recortó no está: el modelo vuelve a llamar consultar_fichas."""
    ids, paginas = set(), []
    for m in messages:
        for b in m["content"] if isinstance(m["content"], list) else ():
            if _campo(b, "type") == "tool_use" and _campo(b, "name") == "consultar_fichas":
                ids.add(_campo(b, "id"))
            elif _campo(b, "type") == "tool_result" and _campo(b, "tool_use_id") in ids and not _campo(b, "is_error"):
                try:
                    paginas += json.loads(_campo(b, "content"))
                except (TypeError, ValueError):
                    pass
    return [{**p, "pdf_url": _pdf_url(p["documento_id"])} for p in paginas]


_NUMERO_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _numeros(texto):
    """Los números de un texto, como float: "1-1.25 kg/m2" -> {1, 1.25, 2}; "1,5" -> {1.5}."""
    return {float(n.replace(",", ".")) for n in _NUMERO_RE.findall(texto or "")}


# Unidades de un rendimiento (ya con _fold: "m²" -> "m2"): forma -> (tipo, factor a la base del tipo). Bases:
# m2, m, kg, l. Es un conjunto cerrado -- no crece con el catálogo ni con las marcas --; una unidad que falte
# no da un número malo: la cuenta no se hace y el cliente va al mostrador (queda en el log).
# El galón no se convierte a litros: el de pintura en México suele ser de 4 L (ver <quantities>); "gal"
# solo cuadra con un producto que se vende por galón. "ml" es mililitro, no metro lineal.
UNIDADES_MEDIDA = {
    **dict.fromkeys(["m2", "mt2", "mts2", "metro cuadrado", "metros cuadrados"], ("area", 1)),
    **dict.fromkeys(["ft2", "sq ft", "pie cuadrado", "pies cuadrados"], ("area", 0.09290304)),
    **dict.fromkeys(["m", "metro", "metros", "m lineal", "m lineales", "metro lineal", "metros lineales"], ("longitud", 1)),
    **dict.fromkeys(["ft", "pie lineal", "pies lineales"], ("longitud", 0.3048)),
    **dict.fromkeys(["kg", "kgs", "kilo", "kilos", "kilogramo", "kilogramos"], ("peso", 1)),
    **dict.fromkeys(["g", "gr", "grs", "gramo", "gramos"], ("peso", 0.001)),
    **dict.fromkeys(["lb", "lbs", "libra", "libras"], ("peso", 0.45359237)),
    **dict.fromkeys(["l", "lt", "lts", "litro", "litros"], ("volumen", 1)),
    **dict.fromkeys(["ml", "mililitro", "mililitros"], ("volumen", 0.001)),
    **dict.fromkeys(["gal", "galon", "galones"], ("galon", 1)),
}
_MEDIDA = {"area", "longitud"}  # lo que mide el cliente (`unidad` de rendimiento)
_NUM = r"\d+(?:[.,]\d+)?"
_UNIDAD = r"(?<![a-z])(?:" + "|".join(sorted(map(re.escape, UNIDADES_MEDIDA), key=len, reverse=True)) + r")(?![a-z0-9])"
# "<a>[-<b>] <unidad> [por|/|x [cada] [<n>] <unidad o presentación> [de <n> <unidad>]]":
# "1-1.25 kg/m2", "10 m2 por litro", "4 a 5 m2 por saco de 20 kg", "1 kg por cada m2".
_CIFRA_RE = re.compile(
    rf"({_NUM})(?:\s*(?:-|–|a|al)\s*({_NUM}))?\s*({_UNIDAD})"
    rf"(?:\s*(?:/|por|x|per|each)\s*(?:cada\s+)?(?:({_NUM})\s*)?({_UNIDAD}|[a-z]+)"
    rf"(?:\s+de\s+({_NUM})\s*({_UNIDAD}))?)?")
_POR_MANO_RE = re.compile(r"\b(?:por|cada|x)\s+(?:mano|capa)\b")


def _float(n):
    return float(n.replace(",", "."))


def _rendimientos(texto):
    """Los rendimientos de un texto: un número pegado a una unidad de área o de longitud, de un lado o del
    otro ("1-1.25 kg/m2", "5 m2 por saco"). "4.5 a 5.5 litros de agua" y "2.1 N/mm2" no son rendimientos.
    Cada uno: {lo, hi, num: unidad del número, den: unidad o presentación de abajo (o None), den_n: cuántos
    de abajo, tam: (n, unidad) de "por saco de 20 kg"}."""
    out = []
    for a, b, num, den_n, den, tam_n, tam_u in _CIFRA_RE.findall(_fold(texto or "")):
        tipos = {UNIDADES_MEDIDA[num][0], UNIDADES_MEDIDA.get(den, ("",))[0]}
        if tipos & _MEDIDA:
            lo, hi = sorted([_float(a), _float(b or a)])
            out.append({"lo": lo, "hi": hi, "num": num, "den": den or None, "den_n": _float(den_n) if den_n else 1,
                        "tam": (_float(tam_n), tam_u) if tam_n else None})
    return out


def _presentacion(nombre):
    """Cuánto trae el producto, del nombre del POS: "SELLOTEX G GRIS 25 KG" -> (25, "kg"); "19 LTS" -> (19, "lts");
    "1801 GALON MULTITONO" -> (1, "galon"): el número antes de GALON es la clave del producto, no cuántos
    galones trae. None si el nombre no lo dice."""
    t = _fold(nombre)
    for n, u in re.findall(rf"({_NUM})\s*({_UNIDAD})", t):
        if UNIDADES_MEDIDA[u][0] in {"peso", "volumen"}:
            return _float(n), u
    return (1.0, "galon") if re.search(r"\bgalon\b", t) else None


def _en(cantidad, unidad, tipo):
    """`cantidad` de `unidad` en la base de `tipo`, o None si la unidad es de otro tipo."""
    t, f = UNIDADES_MEDIDA.get(unidad, (None, 0))
    return cantidad * f if t == tipo else None


def _cuantos(cita, medida, tipo_medida, manos, nombre):
    """Cuántas unidades del producto hacen falta para `medida` (m2 o m, según `tipo_medida`), con el
    rendimiento de la cita. La operación sale de la unidad, nunca del modelo:
    - producto por medida ("1.25 kg/m2"): medida × consumo (el extremo alto del rango) → ÷ lo que trae;
    - medida por producto ("10 m2/l"): medida ÷ cobertura (el extremo bajo) → ÷ lo que trae;
    - medida por presentación ("5 m2 por saco"): medida ÷ cobertura = unidades (si dice "saco de 20 kg" y el
      producto trae otra cosa, se convierte con lo que trae).
    Por mano o capa ("por mano"): × manos. -> (unidades, None) o (None, por qué no se puede).
    ponytail: "m2 por saco" sin tamaño supone que el saco de la ficha es la presentación del producto."""
    trae = _presentacion(nombre)
    for r in _rendimientos(cita):
        num_t = UNIDADES_MEDIDA[r["num"]][0]
        den_t = UNIDADES_MEDIDA.get(r["den"], (None,))[0]
        if den_t == tipo_medida and num_t in {"peso", "volumen", "galon"}:  # consumo: producto por m2
            por_medida = _en(r["hi"], r["num"], num_t) / _en(r["den_n"], r["den"], tipo_medida)
            producto, tipo_producto = medida * por_medida, num_t
        elif num_t == tipo_medida and r["den"]:  # cobertura: m2 por algo
            cubre = _en(r["lo"], r["num"], tipo_medida)
            if den_t in {"peso", "volumen", "galon"}:
                producto, tipo_producto = medida / cubre * _en(r["den_n"], r["den"], den_t), den_t
            elif r["tam"] and UNIDADES_MEDIDA[r["tam"][1]][0] in {"peso", "volumen", "galon"}:
                tipo_producto = UNIDADES_MEDIDA[r["tam"][1]][0]
                producto = medida / cubre * _en(r["tam"][0], r["tam"][1], tipo_producto)
            else:  # por saco, cubeta, rollo...: ya son unidades
                producto, tipo_producto = medida / cubre, None
        else:
            continue
        if _POR_MANO_RE.search(_fold(cita)):
            producto *= manos
        if tipo_producto is None:
            return math.ceil(round(producto, 6)), None
        if trae is None or UNIDADES_MEDIDA[trae[1]][0] != tipo_producto:
            return None, f"the quote is per {r['den'] or r['num']} and «{nombre}» doesn't say how much it holds in that unit"
        return math.ceil(round(producto / _en(trae[0], trae[1], tipo_producto), 6)), None
    return None, "the quote doesn't say per what (per bag, per liter, per m²…)"




async def elegir_producto(store, turno, skus, persist_image=None):
    """El tool `elegir_producto`: varios productos pueden ser el que el cliente pregunta ("un
    adhesivo kleb": cerámico, porcelanato, piso sobre piso...) y hay que saber cuál antes de dar su
    rendimiento. Tarjetas sin texto con «Calcular este» (`accion`, ver chat.html) en vez de
    «Agregar»; el botón manda "Calcular: <nombre>". Cada sku tiene que venir del search_catalog de
    este turno, y tienen que ser 2 o más: con uno no hay qué escoger."""
    buscados = {p["sku"] for g in turno["grupos"] for p in g["productos"]}
    fuera = [s for s in skus if s not in buscados or s not in store.catalog_by_sku]
    if fuera:
        raise ValueError(NADA_SE_MANDO + f"{', '.join(fuera)} didn't come from `search_catalog` in this turn. "
                         "Use SKUs from its results.")
    skus = list(dict.fromkeys(skus))
    if len(skus) < 2:
        raise ValueError(NADA_SE_MANDO + "With one product there's nothing to choose: go on with it "
                         "(`consultar_fichas`, then `rendimiento`).")
    tarjetas = [{**await show_product_card(store, s, "", persist_image=persist_image), "accion": "calcular"}
                for s in skus]
    return _fin([ELEGIR[_idioma(store)]], cards=tarjetas)


async def rendimiento(store, turno, sku, documento_id, pagina, cita, area=None, manos=None, unidad=None,
                      persist_image=None):
    """El tool `rendimiento`: cuánto rinde un producto, con la frase de su ficha técnica en la caja de
    la guía -- el número lo dice el fabricante, nunca el modelo. Sin `area`: la frase, la tarjeta y la
    pregunta de la medida (`unidad`). Con `area`: cuántos llevar, y la tarjeta con «Agregar n». La cuenta
    la hace el código (_cuantos): en vivo Haiku dividió 30 m² entre 1.25 kg/m² y salieron 24 sacos en vez
    de 2. Si la unidad no deja hacerla, la frase y "pregunta en el mostrador".

    Candados: el sku existe; la página salió de consultar_fichas en la conversación (del turno o del
    historial, _paginas_leidas) y nombra el producto (_nombrado_en_pagina); la cita está en la página
    (_cita_en_pagina: se muestra el texto del PDF), trae un rendimiento (número pegado a su unidad de
    área o longitud: _rendimientos) y no es prohibida ni riesgosa (revisar_cita); es de este producto y
    su variante, con los mismos candados que las tarjetas de mandar_a_vendedor_con_ficha. El área y las
    manos son números que escribió el cliente (_numeros_del_cliente).
    Como mandar_a_vendedor_con_ficha: cada error cuenta, y al RECHAZOS_ANTES_DEL_RESPALDO intento va
    con el vendedor (sin_dato) -- ir al vendedor nunca se bloquea."""
    idioma = _idioma(store)
    ultimo_intento = turno["rechazos_citas"] + 1 >= RECHAZOS_ANTES_DEL_RESPALDO
    unidad = unidad or "metros_cuadrados"
    tipo_medida = "longitud" if unidad == "metros" else "area"

    def rechazo(motivo):
        if ultimo_intento:
            log.warning("rendimiento sin terminar; respaldo sin_dato (%s)", motivo[:80])
            return mandar_a_vendedor(store, "sin_dato")
        turno["rechazos_citas"] += 1
        raise ValueError(NADA_SE_MANDO + motivo)

    row = store.catalog_by_sku.get(sku)
    if row is None:
        return rechazo(f"Unknown sku {sku!r}: use one from `search_catalog`.")
    pag = next((p for p in [*turno["fichas"], *turno["fichas_previas"]]
                if p["documento_id"] == documento_id and p["pagina"] == pagina), None)
    if pag is None:
        return rechazo("That page didn't come from `consultar_fichas` in this conversation. Call `consultar_fichas` "
                       "and use a `documento_id` and `pagina` from its results.")
    if not _nombrado_en_pagina(row["name"], pag["texto"], store.catalog):
        return rechazo(f"Page {pagina} of «{pag['titulo']}» doesn't name {row['name']}: it's about another product. "
                       "Find the page about this product with `consultar_fichas`; if no page states its yield, "
                       "`mandar_a_vendedor(motivo=\"sin_dato\")`.")
    encontrada = _cita_en_pagina(cita, pag["texto"])
    if encontrada is None:
        return rechazo(f'"{cita}" is not on page {pagina} word for word, or it\'s shorter than {LARGO_CITA[0]} or '
                       f"longer than {LARGO_CITA[1]} characters. Copy the sentence that states the yield exactly "
                       "as it is — never summarize or reword it.")
    # En vivo citó "adicione de 4.5 a 5.5 litros de agua" como el rendimiento del KLEB CERÁMICO: estaba en
    # el PDF y traía números, pero ninguno pegado a m² o a metros.
    if not _rendimientos(encontrada):
        return rechazo(f'"{encontrada[:70]}…" doesn\'t state a yield: it needs a number stuck to m² or meters '
                       "(m² per bag, kg/m², m² per liter, linear meters). Quote the sentence that says how much it "
                       "yields; if the page doesn't say it, `mandar_a_vendedor(motivo=\"sin_dato\")`.")
    prohibido = _texto_prohibido(encontrada)
    if prohibido:
        return rechazo(f'"{encontrada[:70]}…": {prohibido} Pick a different sentence.')
    # Los candados de las tarjetas de mandar_a_vendedor_con_ficha: la cita tiene que ser de ESTE producto y
    # de su variante. En vivo citó "SELLOTEX BLANCO, a razón de 1 kg/m2" para el SELLOTEX G GRIS: la página
    # nombraba el GRIS en otro paso. Una cita que no nombra ningún producto ("Rendimiento: 1 kg/m2") se
    # queda con la página, ya revisada arriba. Aquí la tarjeta no se puede quitar -- es la que escogió el
    # cliente --, así que en vez de quitarla se rechaza la cita.
    vocab = _vocabulario_de_productos(store.documentos, store.catalog)
    if _productos_del_cliente(encontrada, vocab) and not _nombrado_en_pagina(row["name"], encontrada, store.catalog):
        return rechazo(f'"{encontrada[:70]}…" is about another product, not {row["name"]}. Quote the sentence '
                       "about this product; if the page doesn't give its yield, `mandar_a_vendedor(motivo=\"sin_dato\")`.")
    dudosas = _variantes_dudosas([sku], [encontrada], pag["texto"], store.catalog, store.catalog_by_sku, vocab)
    if dudosas:
        _, dice, w, hermanos = dudosas[0]
        aviso = (f"The guide says «{dice}», and you passed {sku}: {row['name']}. This store has:\n"
                 + "\n".join(f"- {r['sku']}: {r['name']}" for r in hermanos)
                 + "\n\nThe quote has to be about the variant the customer picked. Quote the sentence about it; if "
                   "the guide only gives the yield of another variant, `mandar_a_vendedor(motivo=\"sin_dato\")`.")
        log.info("rendimiento de otra variante: %s vs %r", sku, dice)
        if not turno["aviso_tarjetas"]:  # como en las tarjetas: el primer aviso del turno no gasta intentos
            turno["aviso_tarjetas"] = True
            raise ValueError(NADA_SE_MANDO + aviso)
        return rechazo(aviso)
    dichos = turno["numeros_cliente"]
    if area is not None and float(area) not in dichos:
        return rechazo(f"The customer never wrote {area:g}. Pass as `area` the size of the job they wrote, or leave it "
                       "out and the customer is asked for it.")
    if manos is not None and manos != 1 and float(manos) not in dichos:
        return rechazo(f"The customer never wrote {manos} coats. Leave `manos` out (one coat) unless they said how many.")
    cuantos, por_que = (None, None) if area is None else _cuantos(encontrada, float(area), tipo_medida, manos or 1, row["name"])
    try:
        segura = await revisar_cita(encontrada)
    except Exception:  # API caída: ante la duda, no se muestra
        log.exception("el revisor de citas falló; rendimiento va con el vendedor")
        return mandar_a_vendedor(store, "sin_dato")
    if not segura:
        return rechazo(f'"{encontrada}" can\'t be shown alone: read out of the guide, it could lead the customer '
                       "to do something dangerous. Quote the sentence that only states the yield.")

    textos = _textos(RENDIMIENTO, store)
    guia = _guia(pag, idioma, [encontrada], aviso=False)
    intro = [textos["informar"].format(marca=pag["marca"])]
    # Sin la cuenta: la frase de la guía, y cuánto llevar lo calcula el mostrador. Se revisa también sin
    # `area`: si la cita no deja hacer la cuenta, no tiene caso preguntarle la medida al cliente.
    if por_que is None and area is None:
        por_que = _cuantos(encontrada, 10.0, tipo_medida, 1, row["name"])[1]
    if por_que:
        log.info("rendimiento sin cuenta (%s): %r", por_que, encontrada[:80])
        tarjeta = await show_product_card(store, sku, "", persist_image=persist_image)
        return _fin(intro, handoff=True, guia=guia, cards=[tarjeta], despues=[textos["sin_cuenta"].format(contacto=_contacto(store))])
    if area is None:
        tarjeta = await show_product_card(store, sku, "", persist_image=persist_image)
        return _fin(intro, guia=guia, cards=[tarjeta], despues=[UNIDADES[idioma].get(unidad, UNIDADES[idioma]["metros_cuadrados"])])
    tarjeta = await show_product_card(store, sku, "", cantidad_sugerida=cuantos, persist_image=persist_image)
    medida = f"{float(area):g} {'m²' if tipo_medida == 'area' else 'm'}"
    con_manos = textos["manos"].format(manos=manos) if _POR_MANO_RE.search(_fold(encontrada)) else ""
    return _fin([textos["cantidad"].format(marca=pag["marca"], medida=medida, manos=con_manos, n=cuantos)], guia=guia,
                cards=[tarjeta])


def search_catalog_queries(store, queries, max_results=25):
    """El tool `search_catalog`: varias búsquedas en una sola llamada, un grupo por búsqueda.
    Cerrado sobre `store` en tool_funcs() — el modelo solo pasa queries/max_results.

    Reparto de los max_results lugares: cada búsqueda toma primero su parte pareja; lo que
    alguna no usó se reparte en orden (la primera búsqueda escoge primero). Un producto que
    ya se mostró en una búsqueda no se repite en otra. Solo se quitan repetidos de lo
    MOSTRADO: el Styrofoam está en la lista completa de "placa aislante" pero no se muestra
    ahí, así que sí sale en su propio grupo."""
    queries = list(dict.fromkeys(q.strip() for q in queries if q.strip()))[:MAX_QUERIES]
    if not queries:
        raise ValueError("queries vacío: manda al menos una búsqueda")

    todos = [_ranked(store, q) for q in queries]
    mostrados = [[] for _ in queries]
    ya_mostrados = set()

    def llenar(i, lugares):
        for palabras, row in todos[i]:
            if lugares <= 0:
                return
            if row["sku"] not in ya_mostrados:
                ya_mostrados.add(row["sku"])
                mostrados[i].append((palabras, row))
                lugares -= 1

    for i in range(len(queries)):  # 1) parte pareja
        llenar(i, max_results // len(queries))
    for i in range(len(queries)):  # 2) lo que sobró, por posición
        llenar(i, max_results - len(ya_mostrados))

    grupos = []
    for query, hits, vistos in zip(queries, todos, mostrados):
        por_palabras = {}
        for palabras, row in hits:
            por_palabras.setdefault(" ".join(palabras), []).append((palabras, row))
        vistos_por_palabras = Counter(" ".join(p) for p, _ in vistos)
        grupos.append({
            "query": query,
            "total": len(hits),
            "mostrando": len(vistos),
            # Con qué palabras coincidió cada producto: así el agente ve si hay muchos
            # productos "de la palabra común" sin mostrar que podrían ser lo que busca.
            # Más palabras primero; entre empatadas, la palabra más específica (menos
            # productos) -- mismo criterio que _ranked. `diferencias` por combinación, no
            # del grupo entero: en "placa aislante" las 129 placas de apagador ahogaban a
            # tubo/colchoneta, y con el orden por cantidad salían antes que "aislante".
            "coincidencias": [
                {"palabras": p, "total": len(grupo), "mostrando": vistos_por_palabras[p],
                 "diferencias": _diferencias(grupo, query)}
                for p, grupo in sorted(por_palabras.items(), key=lambda pg: (-len(pg[0].split()), len(pg[1])))
            ],
            "categorias": dict(Counter(r.get("category") for _, r in hits if r.get("category")).most_common(8)),
            # Prototipo Américas: si el modelo no conoce el precio, no lo puede decir.
            "productos": [{k: v for k, v in _sin_vacios(r).items() if k != "price" or not store.sin_precios}
                          for _, r in vistos],
        })
    return grupos


_CLAVE_RE = re.compile(r"[a-z_]{2,40}")
# Etiquetas de dominio que no dicen nada de la marca -- se ignoran al comparar
# (ver _etiquetas_dominio). "mx"/"us"/... quedan cubiertas por el filtro de
# largo (2 letras); estas son de 3+ y hay que excluirlas a mano -- "com" es la
# que de verdad importa: sin excluirla, "homedepot.com" pasaba para la marca
# "ComexPro" porque "com" es substring de "comexpro" (bug real, encontrado al
# probar con un dominio real).
_ETIQUETAS_GENERICAS = {"www", "com", "co", "org", "net", "info", "biz"}


def _etiquetas_dominio(fuente):
    """Etiquetas "de verdad" del dominio de una URL: sin www/com/mx/org/...,
    sin las de 2 letras o menos (país: mx, us, ...). "comex.com.mx" -> ["comex"];
    "www.crestcoatings.com" -> ["crestcoatings"]."""
    netloc = _fold(urlparse(fuente).netloc)
    return [et for et in netloc.split(".") if len(et) > 2 and et not in _ETIQUETAS_GENERICAS]


def _es_dominio_de_marca(row, fuente):
    """True si el dominio de `fuente` es plausiblemente la página de la marca
    de `row` -- comparación por substring en CUALQUIER dirección entre las
    etiquetas del dominio y la marca (row["brand"]), o si el CSV no la trae
    separada, las palabras de 4+ letras del nombre (varios exports de POS
    meten la marca dentro del nombre, p. ej. "CREST BLUEFENCE MEMBRANA
    IMPERMEABILIZANTE", sin `brand`). Bidireccional porque una marca casi
    nunca es igual al dominio completo: "ComexPro" (marca) vs "comex.com.mx"
    (dominio real) solo hacen match si se busca "comex" DENTRO de "comexpro",
    no al revés.

    ponytail: con un producto sin `brand` y un nombre genérico ("KG. DE
    YESO"), la palabra de respaldo ("yeso") es más floja que una marca real y
    puede coincidir con un dominio que no es realmente el fabricante -- el
    respaldo real ahí es que el superadmin puede borrar una ficha mal
    guardada (ver /admin, list_product_facts). Subir el umbral de 4 letras no
    resuelve el fondo del problema (palabras genéricas de 5+ letras existen
    igual) y si acota de más, rompe el caso real que sí debe pasar (marca
    metida en el nombre, sin campo `brand` separado)."""
    etiquetas = _etiquetas_dominio(fuente)
    if not etiquetas:
        return False
    marca = (row.get("brand") or "").strip()
    candidatas = [_fold(marca).replace(" ", "")] if marca else [
        w for w in _fold(row.get("name") or "").split() if len(w) >= 4
    ]
    if not candidatas:
        return False
    return any(et in c or c in et for et in etiquetas for c in candidatas)


def _host_es(fuente, sitio):
    """True si el dominio registrado de `fuente` es `sitio`.com / `sitio`.com.mx
    (con cualquier subdominio). Por dominio registrado, no por etiqueta suelta:
    "amazon.sitio-falso.com" no es Amazon."""
    host = _fold(urlparse(fuente).hostname or "")
    return bool(re.search(rf"(?:^|\.){re.escape(sitio)}\.com(?:\.mx)?$", host))


# Tiendas de terceros que se aceptan como fuente de una ficha cuando la marca no
# publica el dato (la página del producto exacto; la oficial se prefiere, ver
# <product_facts>).
# ponytail: lista fija; agregar una tienda = una palabra aquí (y en main.ipynb).
_TIENDAS_CONFIABLES = ("amazon", "homedepot")

# Marca (minúsculas, sin espacios ni signos) -> sitio donde vive su ficha
# oficial, cuando _es_dominio_de_marca no lo puede deducir del nombre:
# submarcas cuyo sitio es el del fabricante (Pretul -> truper.com), marcas cuyo
# dominio no se parece al nombre (Square D -> se.com, Black+Decker ->
# blackanddecker.com) y dominios de 2 letras que _etiquetas_dominio descarta
# (3M -> 3m.com). Salió de probar cada marca de catalog.csv contra su sitio real.
# ponytail: lista a mano; una marca nueva que falle = una línea aquí (y en main.ipynb).
_SITIO_DE_MARCA = {
    **dict.fromkeys(("pretul", "volteck", "foset", "fiero", "hermex", "klintek"), "truper"),
    **dict.fromkeys(("surtek", "foy", "lock", "balta"), "urrea"),
    **dict.fromkeys(("vinimex", "pro1000", "realflex"), "comex"),
    **dict.fromkeys(("3m", "scotch", "scotchbrite", "command", "filtrete"), "3m"),
    **dict.fromkeys(("squared", "schneider", "schneiderelectric"), "se"),
    "blackdecker": "blackanddecker",
    "philips": "signify",
    "osram": "ledvance",
    "tolteca": "cemex",
    "apasco": "holcim",
}


def _es_sitio_de_grupo(row, fuente):
    """True si `fuente` es el sitio que _SITIO_DE_MARCA da para la marca de
    `row` -- o, sin `brand`, para alguna palabra de su nombre (mismo respaldo
    que _es_dominio_de_marca)."""
    marca = row.get("brand") or ""
    palabras = [marca] if marca.strip() else (row.get("name") or "").split()
    claves = {re.sub(r"[^a-z0-9]", "", _fold(p)) for p in palabras}
    return any(_host_es(fuente, _SITIO_DE_MARCA[c]) for c in claves if c in _SITIO_DE_MARCA)


def _es_tienda_confiable(fuente):
    return any(_host_es(fuente, t) for t in _TIENDAS_CONFIABLES)


async def guardar_ficha(store, sku, clave, valor, fuente, persist_fact=None):
    """Tool: guarda UN dato investigado de UN producto (ver <product_facts>).
    `row["ficha"]` se actualiza en memoria de inmediato -- mismo patrón que
    `row["image"]` en la búsqueda perezosa de show_product_card -- y
    persist_fact (server.py) lo escribe en product_facts para que ninguna otra
    sesión de esta tienda tenga que volver a investigarlo."""
    row = store.catalog_by_sku.get(sku)
    if row is None:
        raise ValueError(f"sku desconocido: {sku!r} — no viene de un search_catalog real")

    # cualquier cosa que no sea a-z se vuelve "_" -- no solo espacio/guion,
    # también "/" ("interior/exterior"), puntos, etc.
    clave_norm = re.sub(r"[^a-z]+", "_", _fold(clave)).strip("_")
    if not _CLAVE_RE.fullmatch(clave_norm):
        raise ValueError(f"clave inválida: {clave!r} — usa minúsculas y guion bajo, 2-40 caracteres")

    if not valor or len(valor) > 300:
        raise ValueError("valor vacío o demasiado largo (máx 300 caracteres)")

    if not fuente.startswith(("http://", "https://")):
        raise ValueError("fuente debe ser una URL http(s)")
    if not (_es_dominio_de_marca(row, fuente) or _es_sitio_de_grupo(row, fuente)
            or _es_tienda_confiable(fuente)):
        raise ValueError(
            "la fuente no es de la marca de este producto ni de Amazon/Home Depot — busca su "
            "ficha técnica, su página o la tienda en línea de la marca, no un blog ni un foro"
        )

    row["ficha"] = {**row.get("ficha", {}), clave_norm: valor}
    if persist_fact:
        await persist_fact(sku, clave_norm, valor, fuente)

    return {"sku": sku, "clave": clave_norm, "valor": valor, "guardado": True}


# Dos tiempos distintos: cuánto espera la tarjeta antes de salir sin foto, y cuánto
# sigue viva la búsqueda en segundo plano. SerpApi ya tardó 17.8 s en una búsqueda
# real (CUG cinta masking): con un solo timeout de 5 s se pagaba y se tiraba.
IMAGE_CARD_WAIT = 5.0
IMAGE_SEARCH_TIMEOUT = 30.0
# asyncio solo guarda referencias débiles a las tasks: sin esto, una búsqueda que
# sigue después de que la tarjeta salió puede ser recolectada a medio camino.
_BUSQUEDAS_IMAGEN = set()


async def search_product_image(brand, name):
    """Busca una imagen del producto por MARCA + NOMBRE -- nunca por SKU. Un SKU es
    un código interno del reseller la mayoría de las veces (ver BRAND_URL_TEMPLATES
    arriba); un buscador externo no sabe qué es "TL-1055", pero sí sabe qué es
    "Truper martillo de uña 16 oz". Usa SerpApi (Google Images) si hay SERPAPI_KEY
    configurada; sin key no busca -- el catálogo sigue funcionando sin imagen,
    como siempre. Devuelve la primera de las FOTOS_CANDIDATAS que revisar_fotos da por
    buena, o None. Corre completa dentro de la tarea de segundo plano de show_product_card:
    una foto que llega tarde también pasa por el revisor antes de guardarse."""
    key = os.getenv("SERPAPI_KEY")
    query = f"{brand or ''} {name or ''}".strip()
    if not key or not query:
        log.info("imagen: no se busca %r (%s)", query, "sin SERPAPI_KEY" if query else "sin marca ni nombre")
        return None
    # ponytail: se anota ANTES de pedir -- la respuesta puede llegar después de que el
    # turno ya guardó su costo (server.procesar_turno). Cobra de más si SerpApi falla
    # (no cobra búsquedas con error) o si la sirve de su caché; raro y centavos.
    costos.anotar("serpapi", costos.SERPAPI, q=query)
    try:
        async with httpx.AsyncClient(timeout=IMAGE_SEARCH_TIMEOUT) as client:
            resp = await client.get("https://serpapi.com/search", params={
                "engine": "google_images", "q": query, "api_key": key,
            })
            resp.raise_for_status()
            resultados = resp.json().get("images_results") or []
    except (httpx.HTTPError, ValueError) as e:
        # Nunca str(e): un HTTPStatusError trae la URL completa, con ?api_key=...
        status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        log.warning("imagen: SerpApi falló para %r: %s %s", query, type(e).__name__, status or "")
        return None
    candidatas = [r for r in resultados[:FOTOS_CANDIDATAS] if r.get("thumbnail") and r.get("original")]
    url = await revisar_fotos(brand, name, candidatas) if candidatas else None
    log.info("imagen: %r -> %s", query, url or "ninguna sirve")
    return url


# Salió en producción: «CEMENTO 25 KGS PORTLAND GRIS» (sin marca en el catálogo) se quedó con la
# foto de un saco CEMEX, el primer resultado de Google. Prueba fuera del chat (2026-10-11, 6
# productos): pidiéndole a Haiku "¿cuál sirve?" aceptó CEMEX para un mortero sin marca; pidiéndole
# que solo DESCRIBA cada foto y decidiendo en código (_elegir_foto), 6/6. Ve las miniaturas de
# Google (https, siempre descargables): con las originales tardó el doble, costó el triple y 4 de 6
# no se pudieron descargar. ~1.2 s y ~$0.0002 por producto, una sola vez.
FOTOS_CANDIDATAS = 5
REVISOR_FOTOS = """You describe candidate photos for a hardware store's catalog entry. For EACH numbered photo, write one line:
<n>|<brand or logo printed on the product or packaging, or NONE>|<SAME if it shows the same kind of product as the catalog name, else OTHER>|<YES if that brand is the catalog brand or one of its sub-brands, NO if it is another brand, NONE if no brand is visible>
Only those lines."""


def _elegir_foto(respuesta, marca):
    """Número (1..n) de la primera foto que sirve según las líneas de REVISOR_FOTOS, o 0.
    Sin marca en el catálogo solo pasa una foto sin marca visible: no sabemos cuál vende la
    tienda (decisión del usuario: un producto sin marca se queda sin foto antes que con una ajena).
    Con marca, solo la de esa marca o una submarca."""
    for linea in respuesta.splitlines():
        p = [x.strip().upper() for x in linea.split("|")]
        if len(p) < 4 or not p[0].isdigit() or p[2] != "SAME":
            continue
        if (p[3] == "YES") if marca else (p[1] == "NONE"):
            return int(p[0])
    return 0


async def revisar_fotos(brand, name, candidatas):
    """URL original de la primera candidata que es este producto, o None. Si la API falla, None:
    sin foto antes que una equivocada (se vuelve a buscar la próxima vez que se muestre).
    ponytail: si termina después de que el turno guardó su costo (búsqueda lenta, en segundo
    plano), estos ~$0.0002 no se anotan."""
    content = []
    for i, c in enumerate(candidatas, 1):
        content += [{"type": "text", "text": f"Photo {i}:"},
                    {"type": "image", "source": {"type": "url", "url": c["thumbnail"]}}]
    content.append({"type": "text", "text": f"<product>name: {name}\nbrand: {brand or '(empty)'}</product>"})
    try:
        r = await client.messages.create(
            model=model, max_tokens=200, system=REVISOR_FOTOS, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": content}],
        )
    except Exception:
        log.exception("imagen: el revisor de fotos falló para %r; sin foto", name)
        return None
    costos.claude(model, r.usage)
    texto = "".join(b.text for b in r.content if b.type == "text").strip()
    k = _elegir_foto(texto, (brand or "").strip())
    log.info("imagen: revisor %r -> %s", name, texto.replace("\n", " / "))
    return candidatas[k - 1]["original"] if 0 < k <= len(candidatas) else None


async def _buscar_y_guardar_imagen(row, persist_image):
    url = await search_product_image(row["brand"], row["name"])
    if url:
        row["image"] = url
        if persist_image:
            await persist_image(row["sku"], url)


async def show_product_card(
    store, sku, texto, descripcion=None, ubicacion=None, cantidad_sugerida=None,
    persist_image=None,
):
    # nombre/precio/imagen salen del catálogo por sku, nunca de lo que el modelo
    # retipeó — una URL de imagen es una cadena larga y opaca, justo el tipo de
    # cosa que un LLM transcribe casi bien pero no exacta.
    row = store.catalog_by_sku.get(sku)
    if row is None:
        raise ValueError(f"sku desconocido: {sku!r} — no viene de un search_catalog real")
    prohibido = _texto_prohibido(texto) or _texto_prohibido(descripcion)
    if prohibido:
        raise ValueError(NADA_SE_MANDO + prohibido)

    # Búsqueda perezosa: solo cuando ni el CSV ni BRAND_URL_TEMPLATES (M3, al
    # subir el catálogo) dejaron una imagen. `row` es el mismo dict que vive en
    # store.catalog_by_sku (y en store.catalog), así que escribirle aquí ya lo
    # cachea para el resto de la sesión; persist_image (server.py) lo guarda en
    # la DB para que ninguna otra sesión/cliente tenga que volver a pagar la
    # búsqueda por este producto. Si tarda más de IMAGE_CARD_WAIT la tarjeta sale sin
    # foto, pero la búsqueda sigue y la guarda para el siguiente que vea el producto.
    if not row.get("image") and sku not in store.fotos_fijas:
        busqueda = asyncio.create_task(_buscar_y_guardar_imagen(row, persist_image))
        _BUSQUEDAS_IMAGEN.add(busqueda)
        busqueda.add_done_callback(_BUSQUEDAS_IMAGEN.discard)
        hecho, _ = await asyncio.wait({busqueda}, timeout=IMAGE_CARD_WAIT)
        if not hecho:
            log.info("imagen: %s tarda más de %ss, la tarjeta sale sin foto y se sigue buscando",
                     sku, IMAGE_CARD_WAIT)

    return {
        "type": "product_card",
        "sku": row["sku"],
        "nombre": row["name"],
        "texto": texto,
        "precio": None if store.sin_precios else row["price"],
        "imagen": row["image"],
        "instructivo": row.get("manual_url"),
        "descripcion": descripcion,
        "ubicacion": ubicacion,
        # <quantities>: cuánto debe agregar el cliente al carrito, ya calculado
        # por el modelo (rendimiento/cobertura). None = "agregar al carrito"
        # arranca en 1, como cualquier producto que no depende de una medida.
        "cantidad_sugerida": cantidad_sugerida,
        # PZ/KG/MTS/M3/... -- sin esto un "21.4" de existencia es ambiguo. None
        # si el CSV no la trae (la mayoría de exports no la separan del stock).
        "unidad": row.get("unit"),
        # No bloqueamos la venta por un número de inventario que no es confiable
        # (export sucio, conteo desfasado, material a granel) -- se deja agregar
        # al carrito siempre, y esto solo avisa que hay que confirmar en caja.
        "aviso_stock": (
            ("Sin existencia confirmada en sistema — disponible sujeto a confirmación de la tienda."
             if store.channel == "online" else
             "Sin existencia confirmada en sistema — disponible sujeto a confirmación en mostrador.")
            if not isinstance(row["stock"], (int, float)) or row["stock"] <= 0
            else None
        ),
    }


search_catalog_schema: ToolParam = {
    "name": "search_catalog",
    "description": (
        "Search this store's live product catalog. Keywords are matched against each product's "
        "name, category and brand, so you can search by what the thing is ('pintura impermeable', "
        "'cordless drill'), by category ('plomería', 'tornillería') or by brand ('Truper', "
        "'DeWalt'). Returns the matching products with their SKU, name, category, brand, price "
        "and current stock.\n\n"
        "Use your own knowledge to decide what to search for — which kind of product, material "
        "or part fits. Never for facts about a specific product (what it's for, whether it can "
        "be tinted, its yield): those come from this tool or from web results. Then call this "
        "tool to find out whether this particular store carries it and at what price.\n\n"
        "What you must never invent is the products themselves. SKUs, prices and stock come only "
        "from this tool's results — never from general knowledge, never from what a hardware "
        "store 'usually' stocks. An empty list means this store has nothing matching: say so and "
        "offer the closest thing it does carry, or send the customer to a staff member. Before "
        "concluding the store doesn't carry something, retry with synonyms or a broader term "
        "('rasqueta' → 'espátula', 'taladro inalámbrico' → 'taladro').\n\n"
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
                    "How many products to return. 25 is the default and usually right; only ask "
                    "for more when the customer is comparing many options."
                ),
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


# El que ve el asistente: varias búsquedas en una llamada (search_catalog_queries).
# search_catalog_schema de arriba se queda como está: otros módulos lo usan con una sola query.
search_catalog_queries_schema: ToolParam = {
    "name": "search_catalog",
    "description": (
        "Search this store's live product catalog. It is the only source of which products this "
        "store carries and of their SKU, price and stock.\n\n"
        "WHEN TO CALL IT\n"
        "Before naming any product, price or aisle to the customer. Use your own knowledge to "
        "decide what to search for — which kind of product, material or part fits the need. "
        "Never use it for facts about a specific product (what it's for, whether it can be "
        "tinted, its yield): those come from this tool's results or from web results.\n\n"
        "HOW A SEARCH MATCHES\n"
        "Each search is split into words, and every word is matched on its own against each "
        "product's name, category and brand. Accents, plurals and small typos don't matter (a "
        "word the catalog doesn't have is corrected to the closest catalog word). A product "
        "matches if it has any of the words; products with more of the words rank first, and "
        "among those with the same number of words, the ones with the rarer word rank first. "
        "So one search already covers each of its words — repeating one of its words in "
        "another search finds nothing new.\n\n"
        "INPUT\n"
        "- `queries`: 1 to 4 searches, most important first. Each is plain keywords — what it "
        "is, its category, brand, material or size — in the customer's language, not a "
        "sentence. Start with every detail the customer gave; you may add the same search "
        "without its least important word.\n"
        "- The first call of every turn must also include at least one other name the same "
        "product goes by in stores — a trade name, its material, or the brand name people use "
        "for the whole category — with a word your first search doesn't have. Stores often "
        "list products that way, without the customer's word. If the first call of a turn "
        "lacks one, it is rejected with an error and nothing is searched: add the other name "
        "and call again. Later calls in the same turn (a product line, a more specific search) "
        "don't need one.\n"
        "- `max_results`: total products to return across all searches. 25 is the default "
        "and usually right; only ask for more when the customer is comparing many options.\n\n"
        "HOW RESULTS ARE SHARED\n"
        "Each search gets an equal share of `max_results`. Space a search doesn't use goes to "
        "the earliest searches first. A product already shown under one search is not "
        "repeated under another.\n\n"
        "OUTPUT\n"
        "A list with one group per search, in the order you sent them:\n"
        "- `query`: the search.\n"
        "- `total`: how many products in the whole catalog match it.\n"
        "- `mostrando`: how many of them are shown in `productos`.\n"
        "- `coincidencias`: for each combination of the search's words, how many products "
        "matched exactly those words (`total`) and how many of them are shown (`mostrando`). "
        "Compare them to see what's hidden and which word it matched. Each entry also has "
        "`diferencias`: words from those products' names that separate them from each other, "
        "with how many products have each (e.g. tubo, colchoneta, aerosol, cubeta).\n"
        "- `categorias`: the most common categories among all matching products, shown or not "
        "— what kind of products are hidden.\n"
        "- `productos`: the products shown, best first: `sku`, `name`, `category`, `price`, "
        "`stock`, `unit` and `image`, plus `description`, `brand`, `manual_url` and `ficha` "
        "only when the product has them.\n\n"
        "WHAT YOU MUST NEVER DO\n"
        "Invent products. SKUs, prices and stock come only from this tool's results — never "
        "from general knowledge, never from what a hardware store 'usually' stocks. A result "
        "sharing words with your search is not automatically what the customer asked for; "
        "check it. If every group is empty, this store has nothing matching: say so and offer "
        "the closest thing it does carry, or send the customer to a staff member."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "queries": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "1 to 4 searches, most important first: the customer's words with every "
                    "detail they gave, then (required in the first call of each turn) at least "
                    "one other name the product goes by in stores, with a word the first search "
                    "doesn't have. Plain keywords in the customer's language, not sentences."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": (
                    "Total products to return across all searches. 25 is the default and usually "
                    "right; only ask for more when the customer is comparing many options."
                ),
            },
        },
        "required": ["queries"],
        "additionalProperties": False,
    },
}


show_product_card_schema: ToolParam = {
    "name": "show_product_card",
    "description": (
        "Show a product to the customer as a card with its real name, price, image and aisle.\n\n"
        "WHEN TO CALL IT\n"
        "Once a product is confirmed via `search_catalog` and it is what the customer asked for — a "
        "direct match, one option in a comparison, or one card per option when the customer picked "
        "\"No estoy seguro\". Also to answer a question about a product (its price, where it is, a "
        "fact from its technical sheet): show its card again with the answer in `texto`. Not its yield "
        "when its brand has a guide: that's `rendimiento`.\n"
        "Calling it ends your turn: put every card you want to show in this same reply, as parallel "
        "calls.\n\n"
        "INPUT\n"
        "- `sku`: the exact SKU from the `search_catalog` result. The app looks up the name, price, "
        "image and instructions link in the catalog, so you never retype them.\n"
        "- `texto`: the only words of yours the customer reads. One short sentence in the language "
        "of <store_profile>: why this product or when to pick it — never its name or price, the card "
        "already shows them. With `cantidad_sugerida`, the result and its source (see <quantities>).\n"
        "- `ubicacion`: the aisle/section, reasoned from the store map. Leave it out if nothing on the "
        "map plausibly fits — never invent an aisle number.\n"
        "- `cantidad_sugerida`: how many units to buy, worked out with `calculate` (see <quantities>).\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "\"Esto es lo que tenemos:\", then the cards, each with its `texto`, and buttons to see other "
        "options or ask something else. The customer adds a product to the cart with the card's "
        "\"Agregar\" button — you can't do it for them.\n\n"
        "ERRORS\n"
        "An unknown SKU, or `cantidad_sugerida` without a `calculate` earlier in this turn, is "
        "rejected with an error and nothing reaches the customer: fix it and call again."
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
                "description": (
                    "One short sentence the customer reads under the card: why this product or when "
                    "to pick it. Not its name or price."
                ),
            },
            "ubicacion": {"type": "string", "description": "Aisle/section, reasoned from the store map — omit if nothing plausibly matches."},
            "cantidad_sugerida": {
                "type": "integer",
                "description": (
                    "How many units of THIS product the customer should buy, already worked out from "
                    "the job size and this product's coverage/yield via `calculate` (see <quantities>) "
                    "— rounded UP to a whole number. Omit for anything quantity isn't a calculation "
                    "for (a single tool, a part that's just \"one\"). The backend rejects it unless you "
                    "called `calculate` earlier in this turn."
                ),
            },
        },
        "required": ["sku", "texto"],
        "additionalProperties": False,
    },
}


guardar_ficha_schema: ToolParam = {
    "name": "guardar_ficha",
    "description": (
        "Save ONE fact about a catalog product that you just read on that product's own brand "
        "page, technical sheet or online store (or, failing that, its Amazon/Home Depot page), so future customers get it straight from search_catalog (in "
        "the row's `ficha`) without a new web search. One call per fact — several in parallel "
        "are fine. Only facts about THIS exact product (same brand and name/model); never from "
        "blogs, forums, other retailers or general category info. The backend rejects a source "
        "whose domain isn't the product's brand, Amazon or Home Depot. <product_facts> says which facts to look for."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "sku": {"type": "string", "description": "Exact SKU from the search_catalog result."},
            "clave": {
                "type": "string",
                "description": (
                    "What the fact is. Use one of: tipo, uso, interior_exterior, superficie, "
                    "rendimiento, presentacion, tiempo_secado, manos, compatibilidad, advertencia. "
                    "Only if none fits, a new one in lowercase with underscores."
                ),
            },
            "valor": {
                "type": "string",
                "description": (
                    "The fact exactly as the source states it, short (max 300 characters), with "
                    "units. Never rounded, averaged or combined from several sources."
                ),
            },
            "fuente": {"type": "string", "description": "URL of the brand page or technical sheet you read it on."},
        },
        "required": ["sku", "clave", "valor", "fuente"],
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
        "rate, converting units, splitting a cost — even when it "
        "looks simple. You're not reliable at arithmetic; this tool is. The size of each "
        "presentation (liters in a galón or cubeta) comes from the product's name or its sheet, "
        "never from a standard conversion.\n\n"
        "This only does the math — it never supplies the numbers that go into it. Every value "
        "you plug in still has to come from `search_catalog` or a `web_search`/`web_fetch` "
        "result, per <grounding> above."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "A plain arithmetic expression, e.g. '40 * 2 / 10'.",
            },
        },
        "required": ["expression"],
        "additionalProperties": False,
    },
}

preguntar_schema: ToolParam = {
    "name": "preguntar",
    "description": (
        "Ask the customer ONE question to narrow down which product they need. You never write the "
        "question: you pick `opciones` and a `plantilla`, and the app writes the message and the "
        "buttons.\n\n"
        "WHEN TO CALL IT\n"
        "After `search_catalog` in this same turn, when the results hold more than one kind of "
        "product, or one product in several sizes, presentations or colors, and the answer changes "
        "which product you show. Calling it ends your turn: the customer answers on the next one.\n\n"
        "ORDER\n"
        "The kind of product first (`tipo`, `necesidad`, `uso`, `material`, `color`), then its size "
        "or presentation (`medida`, `presentacion`). The kinds come from the `diferencias` of what the "
        "customer asked for; a customer who asked for a specific kind already chose it, so ask about "
        "its variants. Offer other products from other groups only if they could really be what the "
        "customer is looking for. If what they asked for has no kinds to choose from, ask the size.\n\n"
        "INPUT\n"
        "- `opciones`: 2 or more, in lowercase, each one a few words. Build each option from "
        "`diferencias`, the product names and your own searches of this turn — \"colchoneta "
        "aislante\" is colchoneta from `diferencias` plus aislante from your search. All the words "
        "of an option must appear together in the name of one product from this turn's results, "
        "so it names something the store really has. Sizes are "
        "written as the names write them (1/2\", 19 lts). Send every option that could be what the "
        "customer needs — each one gets its own button, there's no limit.\n"
        "- `plantilla`: which question the customer sees:\n"
        "  - `tipo`: \"Tenemos A, B y C. ¿Cuál quieres?\"\n"
        "  - `necesidad`: \"Tenemos A, B y C. ¿Qué necesitas?\"\n"
        "  - `uso`: \"Tenemos A, B y C. ¿Para qué lo usarías?\"\n"
        "  - `material`: \"Lo hay de A, B y C. ¿Cuál prefieres?\"\n"
        "  - `medida`: \"Lo tenemos en A, B y C. ¿Qué medida necesitas?\"\n"
        "  - `presentacion`: \"Viene en A, B y C. ¿Cuál te llevas?\"\n"
        "  - `color`: \"Lo tenemos en A, B y C. ¿Qué color buscas?\"\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "The plantilla's message, one button per option, then \"Otro\" and \"No estoy seguro\". With "
        "more than 4 options the message doesn't list them (\"Lo tenemos en muchos colores. ¿Cuál "
        "buscas?\") — the buttons still show every one.\n\n"
        "ERRORS\n"
        "If an option breaks a rule — a word that isn't in any product name of the results, words "
        "that don't appear together in one product's name, no search in this turn — nothing reaches "
        "the customer and the error says exactly what to fix. Fix it and call `preguntar` again. "
        "Asking the size before the kind gets a warning once: follow it, or send the same call again "
        "if none of the kinds it lists is one a customer would recognize."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "opciones": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "2 or more options, lowercase, built from `diferencias` and the product names of "
                    "this turn's results; all the words of an option appear together in one product's name."
                ),
            },
            "plantilla": {
                "type": "string",
                "enum": ["tipo", "necesidad", "uso", "material", "medida", "presentacion", "color"],
                "description": "Which question the customer sees (see the list above).",
            },
        },
        "required": ["opciones", "plantilla"],
        "additionalProperties": False,
    },
    # Sin "strict" a propósito: en la prueba en vivo, con strict, Haiku rompía los acentos de
    # las opciones ("hidráulico" -> "hidrfffffffaul", "plástico" -> "pl\\tico"). preguntar()
    # ya valida plantilla y opciones en código.
}


preguntar_cantidad_schema: ToolParam = {
    "name": "preguntar_cantidad",
    "description": (
        "Ask the customer the size of the job, to work out how much to buy (see <quantities>).\n\n"
        "WHEN TO CALL IT\n"
        "Once the product is settled, when how much to buy depends on the size of the job (paint, "
        "waterproofing, cable, tile…) and the customer hasn't said it. Calling it ends your turn. Not for a "
        "product whose guide you read with `consultar_fichas`: `rendimiento` asks the size, and only if the "
        "guide states the yield.\n\n"
        "INPUT\n"
        "- `unidad`: `metros_cuadrados` (an area to paint or cover), `metros` (a length of cable, "
        "pipe, hose), `litros` or `piezas`.\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "An open question with no buttons (\"¿Cuántos metros cuadrados necesitas cubrir?\") — the "
        "customer types the number, which you then use with `calculate`."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "unidad": {
                "type": "string",
                "enum": ["metros_cuadrados", "metros", "litros", "piezas"],
                "description": "What the customer has to measure.",
            },
        },
        "required": ["unidad"],
        "additionalProperties": False,
    },
}


responder_schema: ToolParam = {
    "name": "responder",
    "description": (
        "Answer everything that isn't about finding a product, with a fixed message. Calling it ends "
        "your turn.\n\n"
        "WHEN TO CALL IT — `motivo`, and what the customer sees:\n"
        "- `saludo`: a greeting with no product in it → \"¡Hola! ¿Qué producto buscas?\". A greeting "
        "that names a product is a product request, and so is a question about one (\"¿cuánto rinde…?\"): "
        "search instead. After searching, `saludo` is rejected.\n"
        "- `gracias`: the customer thanks you → \"¡Con gusto! Si necesitas algo más, aquí estoy.\"\n"
        "- `despedida`: the customer says goodbye → \"¡Que te vaya bien!\"\n"
        "- `agregar`: the customer asks you to add something to the cart (\"agrégamelo\") → how to do "
        "it with the card's \"Agregar\" button. You can't add anything yourself.\n"
        "- `carrito`: how to see the cart or place the order → \"Toca el carrito…\"\n"
        "- `orden`: the customer asks about their order → the app writes their real order number and "
        "total, or that they don't have one yet. Never make up an order, a number or a time.\n"
        "- `trabajo_manual`: before searching, when the product may need work at the store (mixing or "
        "tinting paint, cutting cable, pipe, glass or wood, copying a key) → asks whether they need "
        "the store to prepare it, with the buttons \"Que me lo preparen\" and \"Solo me lo llevo\".\n"
        "- `foto_borrosa`: a photo too blurry or generic to search → asks for a closer photo or the "
        "product's name.\n"
        "- `fuera_de_tema`: anything outside hardware and home-improvement → says you only help with "
        "the store's products."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "motivo": {
                "type": "string",
                "enum": ["saludo", "gracias", "despedida", "agregar", "carrito", "orden", "trabajo_manual",
                         "foto_borrosa", "fuera_de_tema"],
                "description": "Which fixed message the customer sees (see the list above).",
            },
        },
        "required": ["motivo"],
        "additionalProperties": False,
    },
}


mandar_a_vendedor_schema: ToolParam = {
    "name": "mandar_a_vendedor",
    "description": (
        "Send the customer to a salesperson at the counter, with a fixed message. Calling it ends "
        "your turn. The store counts these to see what reaches its salespeople.\n\n"
        "WHEN TO CALL IT — `motivo`:\n"
        "- `diagnostico`: the customer describes a problem or symptom instead of a product (\"tengo "
        "humedad\", \"gotea la llave\"), a photo shows damage, the job needs several different "
        "products, or it's code-related, structural, gas or high-voltage. Without searching the "
        "catalog or guessing the cause. If the store has guides (<fichas_disponibles>), call "
        "`consultar_fichas` first — without it this motivo is rejected — and if a page is about "
        "the problem, use `mandar_a_vendedor_con_ficha` instead, after searching the catalog for "
        "the products that page names.\n"
        "- `trabajo`: the customer tells you a job they want to do somewhere (\"quiero <verbo> mi <lugar>\") "
        "instead of asking for a product, even if it names one product. With guides, same rule as `diagnostico`.\n"
        "- `trabajo_manual`: the customer wants the store to prepare the product (mix, tint, cut, "
        "copy). No card and no quantity math: the counter handles both.\n"
        "- `sin_dato`: the quantity depends on a `rendimiento` the brand's technical sheet doesn't "
        "state.\n"
        "- `no_lo_tenemos`: `search_catalog` found nothing close to what the customer needs, after "
        "trying other names.\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "A short, friendly message sending them to the counter, written by the app for each motivo."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "motivo": {
                "type": "string",
                "enum": ["diagnostico", "trabajo", "trabajo_manual", "sin_dato", "no_lo_tenemos"],
                "description": "Why the customer goes to a salesperson (see the list above).",
            },
        },
        "required": ["motivo"],
        "additionalProperties": False,
    },
}


consultar_fichas_schema: ToolParam = {
    "name": "consultar_fichas",
    "description": (
        "Search the manufacturers' technical guides (PDF) this store has, listed in "
        "<fichas_disponibles>. Returns up to 3 pages, best match first, each with its `documento_id`, "
        "`marca`, `titulo`, `pagina` and full `texto`, from all the store's guides. Doesn't end your turn.\n\n"
        "WHEN TO CALL IT\n"
        "- A product fact the name doesn't give you (yield/rendimiento, coats, drying time, what "
        "surface it's for), for a product whose brand has a guide: before `web_fetch` or "
        "`web_search`.\n"
        "- A problem or job a guide may cover (\"tengo salitre\", \"¿cómo impermeabilizo mi "
        "cisterna?\"), to send the customer to a salesperson with what the guide says "
        "(`mandar_a_vendedor_con_ficha`).\n"
        "Never to decide which products exist: a product named in a guide is only in this store if "
        "`search_catalog` finds it.\n\n"
        "HOW TO SEARCH\n"
        "Pages are matched by keywords and by meaning. Keep the customer's own nouns — the product "
        "name, the structure or surface — and add the technical term a guide would use for the "
        "problem they describe, if they didn't use it. Never add words about a problem the customer "
        "didn't mention. If the customer named a product, keep its name exactly as they wrote it — "
        "never swap it for a similar-looking one: two names a few letters apart are different "
        "products. Nothing useful → try other technical words once before giving up.\n"
        "If one guide in <fichas_disponibles> is clearly about the customer's problem by its title, "
        "pass that title in `guia`, as it appears there: its pages rank higher, and the other guides "
        "are still searched."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "Technical keywords, in the guide's language. Not a full sentence."},
            "guia": {"type": "string",
                     "description": "Optional: the title of the guide in <fichas_disponibles> that is clearly about it."},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


mandar_a_vendedor_con_ficha_schema: ToolParam = {
    "name": "mandar_a_vendedor_con_ficha",
    "description": (
        "Like `mandar_a_vendedor(motivo=\"diagnostico\")` — the customer goes to a salesperson — "
        "plus what a manufacturer's guide says about their problem. Calling it ends your turn.\n\n"
        "WHEN TO CALL IT\n"
        "The customer describes a problem or a job (see `diagnostico`) and `consultar_fichas`, in "
        "this turn, returned a page about it. Before calling it, `search_catalog` the products your "
        "quotes name, all together in one list, to see which ones this store has. A product that "
        "doesn't come up, this store doesn't carry: don't search it again with other words — call "
        "this tool with the SKUs you found (empty `skus` if none). After 2 searches, more are rejected. "
        "If no page is about it, `mandar_a_vendedor` instead.\n\n"
        "WHAT TO PASS\n"
        "- `documento_id` and `pagina`: the page from `consultar_fichas` that answers it best.\n"
        "- `citas`: 1 to 4 sentences copied WORD FOR WORD from the `texto` of that guide's pages "
        "returned by `consultar_fichas` (20–250 characters each) — that page, or the next ones of the "
        "same guide when the procedure continues there. Quote only the steps that apply to the "
        "customer's case and tell them which product to use and how — the product, how much, how to "
        "apply it — in the guide's order. Skip steps for a situation the customer hasn't described "
        "(\"if there are cracks…\" when they didn't mention cracks). A sentence that could lead the "
        "customer to do something dangerous on their own (acids, solvents, gas, electricity, "
        "drilling walls) is shown with a note that it's best done by a professional. Never summarize, shorten or "
        "reword: a quote that isn't in the guide is rejected.\n"
        "- `skus`: the SKUs, from this turn's `search_catalog` results, of the products your quotes "
        "name — only products the guide really mentions, never a similar one of another brand. "
        "Empty if the store has none of them.\n"
        "- `descripciones`: for each SKU in `skus`, one short sentence (under 150 characters) saying "
        "what the product is and what the customer would use it for here, based on what the guide "
        "says. No numbers, quantities, yields or prices.\n"
        "- `nota` (optional): one short sentence for the customer when the guide gives a choice or a "
        "condition they need to know — use one product OR the other depending on something, as the "
        "guide says. Under 150 characters; no numbers, prices, or products your quotes don't name. "
        "Leave it out when there's nothing like that.\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "A line saying the guide calls for these products (with your `nota`, if any), a button that "
        "opens the PDF on the first page you quoted, "
        "and a card for each SKU with your description (no quantity — the salesperson confirms how "
        "much) — the rest written by the app. The customer does NOT see your quotes: they are how "
        "the app checks that the products come from the guide."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "documento_id": {"type": "string", "description": "`documento_id` of the page, from `consultar_fichas`."},
            "pagina": {"type": "integer", "description": "`pagina` of the page, from `consultar_fichas`."},
            "citas": {"type": "array", "items": {"type": "string"}, "maxItems": 4,
                      "description": "1-4 sentences copied word for word from that guide's pages."},
            "skus": {"type": "array", "items": {"type": "string"},
                     "description": "SKUs from this turn's search_catalog of products the page names."},
            "descripciones": {"type": "object", "additionalProperties": {"type": "string"},
                              "description": "SKU -> one short sentence: what it is and what it's for here."},
            "nota": {"type": "string",
                     "description": "Optional. One short sentence: a choice or condition the guide gives."},
        },
        "required": ["documento_id", "pagina", "citas"],
        "additionalProperties": False,
    },
}


preguntar_guia_schema: ToolParam = {
    "name": "preguntar_guia",
    "description": (
        "Ask the customer which of several guides matches their case, instead of guessing. Calling it "
        "ends your turn.\n\n"
        "WHEN TO CALL IT\n"
        "After `consultar_fichas`, in this turn, returned pages from two or more different guides that "
        "could each be the customer's problem, and the customer hasn't said which case it is — where the "
        "problem is, what surface or structure (\"tengo humedad\" could be a wall, a roof, a basement). "
        "Not when one guide clearly fits, and not when the customer already said it.\n\n"
        "WHAT TO PASS\n"
        "- `guias`: 2 to 4 titles from <fichas_disponibles>, as they appear there: the guides that could "
        "each be the customer's case (the ones `consultar_fichas` returned are a good start).\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "\"Tengo guías para varios casos. ¿Cuál se parece más al tuyo?\" with one button per guide and "
        "\"No estoy seguro\". When they pick one, search again with that title in `guia` and send them to "
        "a salesperson with it (`mandar_a_vendedor_con_ficha`). If they're not sure, `mandar_a_vendedor`."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "guias": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4,
                      "description": "2-4 guide titles from <fichas_disponibles>."},
        },
        "required": ["guias"],
        "additionalProperties": False,
    },
}


elegir_producto_schema: ToolParam = {
    "name": "elegir_producto",
    "description": (
        "Show the products that could be the one the customer asks about, so they pick theirs before "
        "you give its yield or work out how much to buy. Calling it ends your turn.\n\n"
        "WHEN TO CALL IT\n"
        "The customer asks how much a product yields or how much of it to buy, and `search_catalog` in "
        "this turn found several products that could be it (\"un adhesivo kleb\": cerámico, porcelanato, "
        "piso sobre piso). With only one, skip it and go on with that product.\n\n"
        "INPUT\n"
        "- `skus`: 2 or more SKUs from this turn's `search_catalog` results — every product that could "
        "be the one they mean.\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "\"¿Cuál de estos es? Toca «Calcular este» en el tuyo.\" and one card per product with a "
        "«Calcular este» button. Tapping it sends \"Calcular: <product name>\": that's the product they "
        "chose — look up its yield (`consultar_fichas`, then `rendimiento`)."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "skus": {"type": "array", "items": {"type": "string"}, "minItems": 2,
                     "description": "SKUs from this turn's `search_catalog` results."},
        },
        "required": ["skus"],
        "additionalProperties": False,
    },
}


# Sin strict: con strict Haiku garabateaba los acentos (ver preguntar), y la cita va letra por letra.
rendimiento_schema: ToolParam = {
    "name": "rendimiento",
    "description": (
        "Tell the customer how much a product yields — and, once you know the size of the job, how "
        "many to buy — quoting the sentence of its manufacturer's guide. You never write the number and "
        "never do the math: the customer reads the guide's own sentence, and the app works out how many "
        "to buy from its unit. Calling it ends your turn.\n\n"
        "WHEN TO CALL IT\n"
        "The product is settled (one product, or the one the customer picked with «Calcular este»), its "
        "brand has a guide in <fichas_disponibles>, and a page from `consultar_fichas` in this "
        "conversation states its yield.\n"
        "- Without the size of the job: leave `area` out. The customer sees the quote and the card, and "
        "is asked the size of the job (`unidad`).\n"
        "- Once the customer wrote the size of the job: the same quote with `area`.\n"
        "If no page states the yield: `mandar_a_vendedor(motivo=\"sin_dato\")`. If the brand has no "
        "guide, don't use this tool (see <quantities>).\n\n"
        "INPUT\n"
        "- `sku`: the product, from `search_catalog`.\n"
        "- `documento_id` and `pagina`: the page from `consultar_fichas` that states the yield.\n"
        "- `cita`: the sentence of that page that states the yield, copied word for word (20-300 "
        "characters): a number with its unit — m² per bag, kg/m², m² per liter, linear meters. It must be "
        "about this product and the variant the customer picked.\n"
        "- `area`: the size of the job, exactly as the customer wrote it (m², or meters with "
        "`unidad=metros`). Leave it out until they say it.\n"
        "- `manos`: how many coats the customer said, only when the quote is per coat. Leave it out otherwise.\n"
        "- `unidad`: what the customer has to measure — `metros_cuadrados` by default, `metros`, "
        "`litros` or `piezas`.\n\n"
        "WHAT THE CUSTOMER SEES\n"
        "Without `area`: \"Esto dice la guía de <marca> sobre cuánto rinde:\", the guide box with your quote, "
        "the product's card and \"¿Cuántos metros cuadrados necesitas cubrir?\". With it: \"Para <área> m² "
        "necesitas <n>, según la guía de <marca>:\", the same box and the card with \"Agregar <n>\". If the "
        "quote's unit doesn't let the app work it out, the quote and \"pregúntale a uno de nuestros vendedores\".\n\n"
        "ERRORS\n"
        "A page that wasn't returned by `consultar_fichas`, a page or quote about another product or "
        "variant, a quote that isn't on the page word for word or has no yield, or an `area` the customer "
        "never wrote is rejected and nothing reaches the customer: fix it and call again. After 3 tries the "
        "customer goes to a salesperson."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sku": {"type": "string", "description": "SKU from `search_catalog`."},
            "documento_id": {"type": "string", "description": "`documento_id` of the page, from `consultar_fichas`."},
            "pagina": {"type": "integer", "description": "`pagina` of the page, from `consultar_fichas`."},
            "cita": {"type": "string", "description": "The sentence that states the yield, word for word."},
            "area": {"type": "number", "description": "The size of the job, as the customer wrote it."},
            "manos": {"type": "integer", "description": "Coats the customer said, only if the quote is per coat."},
            "unidad": {"type": "string", "enum": ["metros_cuadrados", "metros", "litros", "piezas"],
                       "description": "What the customer has to measure. Default metros_cuadrados."},
        },
        "required": ["sku", "documento_id", "pagina", "cita"],
        "additionalProperties": False,
    },
}

# el type va atado al modelo: esta es la variante básica (Haiku 4.5 / 5.5, ver _WEB_TOOL_TYPES).
# De Sonnet 4.6 / Opus 4.6 en adelante es "web_search_20260209".
# Sin allowed_domains a propósito: abierto, con <web_search_sources> en el
# system prompt guiando por tema en vez de una lista fija por tienda/marca.
web_search_schema = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 5,
}

# Hermano de web_search: en vez de buscar, trae el contenido de una URL exacta.
# Server tool igual que web_search — Anthropic lo corre, no hay función local que
# despachar (ver _run_tools: sus bloques tampoco son "tool_use"). Se usa cuando
# search_catalog/show_product_card YA dieron un manual_url — lee esa URL directo
# en vez de volver a buscar. Mismo versionado atado al modelo que web_search.
web_fetch_schema = {
    "type": "web_fetch_20250910",
    "name": "web_fetch",
    "max_uses": 5,
}

# ponytail: web_search/web_fetch PRIMERO, search_catalog AL FINAL — _stream_kwargs no
# pone cache_control por tool (el prefijo hoy no llega al piso cacheable), pero el
# orden se mantiene por si vuelve, y test_orden_de_tools lo fija.
# ponytail: guardar_ficha desactivado 2026-09-24 -- nunca guardó nada y el
# modelo inventaba datos igual; reactivar = regresarlo aquí y a tool_funcs.
TOOLS = [web_search_schema, web_fetch_schema, show_product_card_schema, calculate_schema,
         preguntar_schema, preguntar_cantidad_schema, responder_schema, mandar_a_vendedor_schema,
         consultar_fichas_schema, mandar_a_vendedor_con_ficha_schema, preguntar_guia_schema,
         elegir_producto_schema, rendimiento_schema, search_catalog_queries_schema]
# Estos terminan el turno: el código manda su plantilla sin volver a llamar al modelo.
TOOLS_FINALES = {"preguntar", "preguntar_cantidad", "responder", "mandar_a_vendedor",
                 "mandar_a_vendedor_con_ficha", "preguntar_guia", "elegir_producto", "rendimiento"}

# El `type` de los server tools va atado al modelo: Haiku 4.5 solo acepta las
# versiones básicas; Sonnet 5 / Opus usan las _20260209 (filtrado dinámico). Sonnet 5 lee fichas a
# media conversación (MODELO_FICHAS), así que va con las básicas también: el historial trae los
# bloques de búsqueda de Haiku. Haiku 5.5 acepta las _20260209, pero suman ~2,900 tokens de
# herramientas de código por llamada y no combinan con ese historial: básicas también.
_BASICAS = ("web_search_20250305", "web_fetch_20250910")
_WEB_TOOL_TYPES = {"claude-haiku-4-5": _BASICAS, "claude-haiku-5-5": _BASICAS, "claude-sonnet-5": _BASICAS}


def tools_for(modelo: str) -> list:
    """TOOLS con la versión de web_search/web_fetch que acepta `modelo`. Mismo
    orden que TOOLS (search_catalog al final, ver test_orden_de_tools)."""
    search, fetch = _WEB_TOOL_TYPES.get(modelo, ("web_search_20260209", "web_fetch_20260209"))
    return [{**web_search_schema, "type": search}, {**web_fetch_schema, "type": fetch}, *TOOLS[2:]]


def nuevo_turno(messages=()):
    """Lo que los tools recuerdan durante UN turno: lo que regresó search_catalog (de ahí
    salen las opciones de `preguntar`), lo que ha dicho el cliente (ver _aviso_de_orden), si
    ya se dio el aviso de orden y cuántas opciones se rechazaron. Igual para las fichas: las
    páginas que regresó consultar_fichas y cuántas citas se rechazaron. `fichas_previas`: las de
    turnos anteriores (ver rendimiento); `numeros_cliente`: los que escribió el cliente (el área);
    `busco_antes`: si ya hubo un search_catalog en turnos anteriores (ver preguntar_cantidad)."""
    return {"grupos": [], "dichos": _lo_que_dijo_el_cliente(messages), "aviso_orden": False, "rechazos": 0,
            "plantilla": None, "fichas": [], "rechazos_citas": 0, "consulto_fichas": False,
            "mensaje": _mensaje_del_cliente(messages), "aviso_producto": False, "ficha_elegida": None,
            "aviso_tarjetas": False, "sugeridas": [], "fichas_previas": _paginas_leidas(messages),
            "numeros_cliente": _numeros_del_cliente(messages), "busco_antes": _busco_antes(messages),
            "busquedas_con_ficha": 0, "avisos_tarjeta": set(), "consultas_fichas": 0}


REVISOR_TARJETAS = """A customer of a hardware store wrote a message, and the store's assistant wants to show them one product. Decide whether that product is what the customer is asking for.

<rules>
- The product name is the store's short catalog label. It rarely repeats the customer's words: it doesn't say where the product is used (a room, a roof, a wall, a garden) or the verb of the job (paint, seal, cut, measure). Judge by what kind of product it is, not by matching words.
- SI: it is the kind of product the customer asked for, or what someone would buy for what they described.
- NO: it is a different kind of product than the one they asked for, even if it shares a word with the message, or it doesn't fit what they described (a different material, a different use, a different size or type they named). When the customer names a product, another product that could do a similar job is NO: the assistant can still offer it, saying it's a substitute.
</rules>

Answer with one word: SI or NO."""


async def revisar_tarjeta(mensaje, row):
    """True si el revisor (una llamada corta, sin pensar) dice que la tarjeta es OTRO producto que el que pidió
    el cliente. Eval fuera del chat (2026-10-07, 33 casos x3, 11 nunca vistos al escribir el prompt): 32/33
    estables; distingue lugar o uso (azotea, sala) de otro producto (placa vs cinta, PVC vs cobre, otra medida).
    Techo: un sustituto muy cercano (clavos -> tornillos para madera) lo da por bueno. Si la API falla, False:
    la tarjeta pasa -- un error técnico nunca debe acabar en "no lo tenemos"."""
    try:
        r = await client.messages.create(
            model=model, max_tokens=5, system=REVISOR_TARJETAS, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": f"<customer>{mensaje}</customer>\n"
                                                  f"<product>{row['name']} ({row.get('category') or ''})</product>"}],
        )
    except Exception:
        log.exception("revisor de tarjetas falló; la tarjeta %s pasa", row["sku"])
        return False
    costos.claude(model, r.usage)
    texto = "".join(b.text for b in r.content if b.type == "text").strip().upper()
    return texto.startswith("NO")


async def _aviso_de_tarjeta(turno, row, catalogo):
    """¿La tarjeta es lo que pidió el cliente? En la prueba A/B (2026-10-07), "busco placa aislante" → Haiku
    5.5 mostró «Cinta aislante negra»: comparte la palabra común y es otro producto.
    1. Filtro gratis (palabras): sospechosa si no trae alguna palabra del mensaje de este turno que el modelo
       también usó en sus búsquedas (sin conectores ni medidas). Solo, avisaba de más con lugar o uso (azotea,
       sala) y verbos (pintar): en vivo, el modelo se rindió con "no lo tenemos" teniendo el impermeabilizante.
    2. Las sospechosas las decide revisar_tarjeta. Si dice que es otro producto, error con aviso UNA vez por sku:
       si el modelo la vuelve a mandar (es un sustituto), pasa.
    ponytail: solo el mensaje de este turno; si dijo el producto en un turno anterior y ahora contestó un chip
    ("No estoy seguro"), no se revisa."""
    mensaje = turno["mensaje"] or ""
    if mensaje.startswith(PREFIJO_CALCULAR) or row["sku"] in turno["avisos_tarjeta"]:
        return
    buscadas = {_singular(p) for g in turno["grupos"] for p in _piezas(g["query"])}
    pedidas = [w for w in dict.fromkeys(_singular(p) for p in _piezas(mensaje)
                                        if len(p) >= 3 and p not in _CONECTORES and not _es_medida(p))
               if w in buscadas]
    texto = " ".join(str(row.get(k) or "") for k in ("name", "description", "category"))
    if all(_trae_palabra(texto, w, catalogo) for w in pedidas) or not await revisar_tarjeta(mensaje, row):
        return
    turno["avisos_tarjeta"].add(row["sku"])
    log.info("tarjeta dudosa: %s para «%s»", row["name"], mensaje[:80])
    raise ValueError(NADA_SE_MANDO + f"A reviewer says «{row['name']}» is a different product than what the customer "
                     f"asked for («{mensaje.strip()}»). If it isn't what they asked for, don't show it: search with other "
                     "words, or if the store doesn't carry it, `mandar_a_vendedor(motivo=\"no_lo_tenemos\")`. If you show "
                     "it as a substitute, say so in `texto` and call `show_product_card` again for it.")


# Fichas: después de consultar_fichas, los productos los nombra la guía con su nombre exacto -- están
# en el catálogo o no, y buscarlos con otras palabras no los hace aparecer. En producción (2026-10-01,
# «Impermeabilización de losas Selloflex Thermo»; la tienda solo tenía CONCREPATCH) Sonnet buscó 9 veces
# hasta acabarse las vueltas. Solo en turnos con fichas: el modo normal sigue explorando sin tope.
BUSQUEDAS_CON_FICHA = 2


def _tope_de_busquedas(turno):
    """Cuenta un search_catalog después de consultar_fichas en el turno; error a partir de la
    BUSQUEDAS_CON_FICHA + 1 (con listas son hasta 8 búsquedas). Sin fichas en el turno, nada."""
    if not turno["consulto_fichas"]:
        return
    if turno["busquedas_con_ficha"] >= BUSQUEDAS_CON_FICHA:
        raise ValueError(
            f"Nothing was searched. You already searched the catalog {BUSQUEDAS_CON_FICHA} times for this "
            "guide's products: what didn't come up, this store doesn't carry. Finish now with what you "
            "found — `mandar_a_vendedor_con_ficha` with those SKUs (empty `skus` if none), or "
            "`rendimiento` / `elegir_producto` if the customer asked how much a product yields.")
    turno["busquedas_con_ficha"] += 1


def tool_funcs(store, persist_image=None, persist_fact=None, turno=None, buscar_orden=None, buscar_fichas=None):
    """TOOL_FUNCS por request: search_catalog, show_product_card y los tools finales
    cerrados sobre el store del turno; calculate no depende de la tienda. persist_image
    (opcional, server.py) es el callback async que show_product_card usa para guardar en
    la DB una imagen recién encontrada -- ver búsqueda perezosa ahí arriba.
    `persist_fact`: callback async opcional que guardar_ficha usa para guardar en la DB
    un dato recién investigado -- mismo patrón que persist_image. `buscar_orden`: mismo
    patrón, trae la última orden de la sesión para `responder(orden)`. `buscar_fichas`: mismo
    patrón, las páginas de las fichas en PDF de la tienda (db.buscar_fichas).
    `turno` (ver nuevo_turno): search_catalog anota ahí lo que regresó y `preguntar` lo lee."""
    turno = nuevo_turno() if turno is None else turno

    def buscar(queries, max_results=25):
        _tope_de_busquedas(turno)
        grupos = search_catalog_queries(store, queries, max_results)
        turno["grupos"] += grupos
        return grupos

    # Todo por nombre: un parámetro nuevo en show_product_card no puede recorrer a los demás de lugar.
    async def tarjeta(sku, texto, **opcionales):
        if sku in store.catalog_by_sku:  # un sku desconocido lo rechaza show_product_card
            await _aviso_de_tarjeta(turno, store.catalog_by_sku[sku], store.catalog)
        return await show_product_card(store, sku, texto, **opcionales, persist_image=persist_image)

    return {
        "search_catalog": buscar,
        "show_product_card": tarjeta,
        "calculate": calculate,
        "preguntar": lambda opciones, plantilla: preguntar(store, turno, opciones, plantilla),
        "preguntar_cantidad": lambda unidad: preguntar_cantidad(store, turno, unidad),
        "responder": lambda motivo: responder(store, motivo, buscar_orden, turno),
        "mandar_a_vendedor": lambda motivo: mandar_a_vendedor(store, motivo, turno),
        "consultar_fichas": (
            lambda query, guia=None: consultar_fichas(store, turno, query, guia, buscar_fichas)
        ),
        "mandar_a_vendedor_con_ficha": (
            lambda documento_id, pagina, citas, skus=(), descripciones=None, nota=None:
            mandar_a_vendedor_con_ficha(store, turno, documento_id, pagina, citas, skus, persist_image, descripciones,
                                        nota)
        ),
        "preguntar_guia": lambda guias: preguntar_guia(store, turno, guias),
        "elegir_producto": lambda skus: elegir_producto(store, turno, skus, persist_image),
        "rendimiento": (
            lambda sku, documento_id, pagina, cita, area=None, manos=None, unidad=None:
            rendimiento(store, turno, sku, documento_id, pagina, cita, area, manos, unidad, persist_image)
        ),
    }


# Mensajes de progreso para el frontend — se disparan en vivo, cuando el modelo
# realmente empieza a llamar ese tool (ver _una_llamada), no simulados.
STATUS_LABELS = {
    "web_search": "Buscando en internet…",
    "web_fetch": "Leyendo instructivo…",
    "search_catalog": "Buscando en catálogo…",
    "consultar_fichas": "Revisando ficha técnica…",
    "calculate": "Calculando…",
    "guardar_ficha": "Guardando lo que encontré…",
}


async def _run_tools(content, funcs, usadas=frozenset(), texto_usuario=""):
    """Regresa (tool_results_para_claude, product_cards, eventos, final).

    `final`: lo que mandó el primer tool de TOOLS_FINALES que pasó (mensajes + chips,
    ver _fin), o None. Con `final`, responder_stream cierra el turno.

    `eventos` son los dicts que server.py escribe a la tabla `events` (M2, punto 6;
    M11: + `card_shown`) vía log_event(**evento) — cada uno ya trae su `kind`.
    agent.py sigue sin importar db.py directo (el cerebro se mantiene espejable al
    notebook) — show_product_card puede tocar la DB, pero solo a través del
    callback persist_image que server.py le pasa, igual que log_event."""
    results = []
    cards = []
    eventos = []
    final = None
    for block in content:
        if block.type != "tool_use":
            continue  # los bloques de web_search los resolvió el servidor
        try:
            # <quantities>: el modelo se saltaba calculate y hacía la cuenta de memoria.
            # Solo cuenta un calculate de una vuelta ANTERIOR: en la misma vuelta todavía
            # no tenía el resultado. ponytail: por turno, no por conversación.
            # Excepción: el número lo dijo el cliente ("10 sacos") — no hay cuenta que
            # hacer, y rechazarlo hacía que el modelo reintentara y repitiera su texto.
            # ponytail: "30 m²" también deja pasar un 30 sin calcular; raro y se nota.
            cantidad = block.input.get("cantidad_sugerida")
            if (block.name == "show_product_card" and cantidad and "calculate" not in usadas
                    and str(cantidad) not in re.findall(r"\d+", texto_usuario or "")):
                raise ValueError(NADA_SE_MANDO + "`cantidad_sugerida` needs a `calculate` in an earlier "
                                 "step of this turn — never do the math yourself. Call `calculate`, then "
                                 "show the card again.")
            # <tools>: el modelo buscaba solo con las palabras del cliente (o las repetía,
            # ["placa aislante", "aislante"]) y nunca veía productos con otro nombre de
            # tienda (Styrofoam). Solo la PRIMERA búsqueda del turno: las siguientes (línea
            # de producto, explorar más específico) no necesitan otro nombre.
            # ponytail: si no existe otro nombre real, el modelo inventa uno de relleno; el
            # filtro de <tools> ("¿es lo que pidió?") descarta lo que traiga sin relación.
            if (block.name == "search_catalog" and "search_catalog" not in usadas
                    and "consultar_fichas" not in usadas  # los nombres de una ficha ya son del producto
                    and not _trae_otro_nombre(block.input.get("queries") or [])):
                raise ValueError(
                    "Nothing was searched. The first search of every turn needs, in the same "
                    "call, at least one other name the product goes by in stores (a trade name, "
                    "its material, or the brand people use for the whole category) with a word "
                    "your first search doesn't have. Repeating a word of your first search "
                    "doesn't count: every word is already searched on its own."
                )
            output = funcs[block.name](**block.input)
            if inspect.isawaitable(output):
                output = await output  # show_product_card: puede buscar+guardar imagen
            if block.name == "show_product_card":
                cards.append(output)
                eventos.append({"kind": "card_shown", "skus": [output["sku"]]})
            if block.name == "search_catalog":
                # Un evento por búsqueda de la lista: la tabla events y la analítica
                # ("Sin resultado" = results_count 0) siguen igual que con una sola query.
                eventos += [{"kind": "search", "query": g["query"], "results_count": g["total"],
                             "skus": [p["sku"] for p in g["productos"]]} for g in output]
            if block.name in TOOLS_FINALES and final is None:
                final = output
                if output["handoff"]:
                    eventos.append({"kind": "handoff", "query": texto_usuario})
            texto, is_error = json.dumps(output, ensure_ascii=False, default=str), False
            log.info("tool %s ok | input=%s", block.name, json.dumps(block.input, ensure_ascii=False)[:300])
        except Exception as e:
            texto, is_error = f"Error: {e}", True
            # Cada rechazo queda en el log de Railway: sin esto, un turno que se acaba las vueltas
            # ("No pude completar la búsqueda") no se podía diagnosticar.
            log.info("tool %s rechazado: %s | input=%s", block.name, str(e)[:300],
                     json.dumps(block.input, ensure_ascii=False)[:300])
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": texto,
            "is_error": is_error,
        })
    return results, cards, eventos, final


def _stream_kwargs(messages, store, modelo=None):
    modelo = modelo or model
    return dict(
        model=modelo,
        # Solo es un tope (no se cobra lo que no se usa). 4000 era el de Haiku 4.5; los demás, 16000.
        max_tokens=4000 if modelo == "claude-haiku-4-5" else 16000,
        system=[
            # 1 hora: tools + SYSTEM_GENERIC (~14.6k tokens) son iguales para TODAS las tiendas, así
            # que el tráfico de cualquiera lo mantiene vivo. Escribirlo cuesta 2x en vez de 1.25x,
            # pero solo se reescribe si toda la plataforma pasa una hora sin clientes (con 5 min, cada
            # hueco de 5+ min lo reescribía). Tiene que ir antes que las marcas de 5 min: la API
            # exige que las de mayor duración vayan primero.
            {"type": "text", "text": SYSTEM_GENERIC, "cache_control": {"type": "ephemeral", "ttl": "1h"}},
            # Lo de la tienda, también 1 hora: se escribe una vez y se lee con cada cliente, y en una
            # ferretería típica pasan 5-60 min entre clientes -- con 5 min se reescribía con casi
            # cada uno. Pierde centavos solo en tiendas con menos de un cliente por hora (análisis
            # 2026-09-27; medir con los huecos entre user_message en `events`).
            {"type": "text", "text": build_system_store(store), "cache_control": {"type": "ephemeral", "ttl": "1h"}},
            *([{"type": "text", "text": especial, "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
              if (especial := build_special_request(store)) else []),
            # M15: sin cache_control a propósito (ver build_campaign).
            *([{"type": "text", "text": campana}] if (campana := build_campaign(store)) else []),
        ],
        tools=tools_for(modelo),
        # Flujo cerrado: toda respuesta es un tool, nunca texto libre -- lo que ve el
        # cliente sale de las plantillas de TOOLS_FINALES y de las cards.
        tool_choice={"type": "any"},
        # Sin pensar, a todos: Sonnet 5 (MODELO_FICHAS) y Haiku 5.5 piensan por default, la API no
        # acepta "any" con thinking en Sonnet 5, y en Haiku 5.5 sería costo sin uso. Haiku 4.5
        # también lo acepta (verificado con count_tokens, 2026-10-07).
        thinking={"type": "disabled"},
        messages=messages,
        # Caché del historial: lo ya mandado (resultados de búsqueda incluidos) se cobra a
        # 10% en la siguiente llamada. Con special_request son 4 marcas = el máximo.
        # Se queda en 5 min a propósito: el historial escribe algo nuevo en cada turno, y con
        # 1 hora cada turno pagaría 2x para ganar solo cuando el cliente tarda 5+ min en contestar.
        # ponytail: pasando MAX_HISTORY la ventana se recorre y cada turno reescribe el
        # caché (1.25x); recortar por bloques si las pláticas largas pesan.
        cache_control={"type": "ephemeral"},
    )


async def _una_llamada(messages, store, modelo=None):
    """Una ida a la API, streameada. Async generator: yield de labels de status
    mientras el modelo trabaja y, al final, un yield del Message ya resuelto
    (distinguible por tipo: str = status, Message = final).

    El semáforo (MC.4) envuelve SOLO esto — no la ejecución de tools."""
    async with API_SEM:
        async with client.messages.stream(**_stream_kwargs(messages, store, modelo)) as stream:
            async for event in stream:
                if event.type == "content_block_start":
                    label = STATUS_LABELS.get(getattr(event.content_block, "name", None))
                    if label:
                        yield label
            message = await stream.get_final_message()
            resp = getattr(stream, "response", None)
            if resp is not None:  # MC.5 — avisa antes de que empiecen los 429
                log.info("ratelimit %s", {k: v for k, v in resp.headers.items() if "ratelimit" in k})
            u = message.usage  # cache_read > 0 = el caché sí está pegando
            log.info("usage input=%s cache_read=%s cache_write=%s output=%s", u.input_tokens,
                     u.cache_read_input_tokens, u.cache_creation_input_tokens, u.output_tokens)
            costos.claude(modelo or model, u)
            yield message


def _fallo(texto, historial):
    # MC.3 — invariante: un turno que falla deja el historial EXACTO como estaba.
    return {"messages": [texto], "cards": [], "suggestions": [], "historial": list(historial)}


def _es_del_cliente(m):
    """Un mensaje que escribió el cliente (texto o foto), no un tool_result."""
    return m["role"] == "user" and not (isinstance(m["content"], list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"]))


def _recortar(historial):
    """Las últimas MAX_HISTORY entradas, empezando en un mensaje del cliente: un corte que
    deja un tool_result sin su tool_use es un 400 permanente de la API. Cada turno cierra
    con lo que vio el cliente como texto del asistente (ver responder_stream), así que cada
    mensaje del cliente es un punto de corte seguro."""
    messages = list(historial[-MAX_HISTORY:])
    inicio = next((i for i, m in enumerate(messages) if _es_del_cliente(m)), len(messages))
    return messages[inicio:]


# Opciones rechazadas en un turno antes de mandar la pregunta abierta (ver responder_stream).
RECHAZOS_ANTES_DEL_RESPALDO = 3


def _contesta_pregunta(messages):
    """¿El último turno del asistente fue un `preguntar`? -> el mensaje nuevo del cliente es
    su respuesta. `messages` ya trae el mensaje nuevo al final."""
    for m in reversed(messages[:-1]):
        if m["role"] == "assistant" and isinstance(m["content"], list):
            usos = [b for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
            if usos:
                return any(u.get("name") == "preguntar" for u in usos)
    return False


async def responder_stream(historial, texto_usuario, store, log_event=None, persist_image=None, image=None,
                          modelo=None, persist_fact=None, buscar_orden=None, buscar_fichas=None):
    """Un turno completo del cliente, en vivo. Async generator: yield de strings
    de status mientras el modelo trabaja, y un único yield final de dict
    {messages, cards, suggestions, historial}.

    Flujo cerrado (ver CLAUDE.md): el modelo nunca escribe lo que ve el cliente. El turno
    termina cuando llama un tool de TOOLS_FINALES (su plantilla es el mensaje) o muestra
    cards (frase fija arriba + cada card con su `texto`).

    `store` (M2): de dónde salen catálogo, mapa y nombre — ya no de globals.
    `log_event` (M2, punto 6): callback async opcional que escribe a `events`.
    `persist_image`: callback async opcional que show_product_card usa para
    guardar una imagen recién encontrada. `persist_fact`: mismo patrón, para
    que guardar_ficha guarde un dato recién investigado. `buscar_orden`: mismo
    patrón, la última orden de la sesión para `responder(orden)`. `buscar_fichas`: mismo
    patrón, las páginas de las fichas en PDF (consultar_fichas). Los cablea
    server.py; el notebook no pasa ninguno.
    `modelo`: None = `model` (el default de producción).
    `image` (M12): dict opcional `{media_type, data}` (base64 ya validado por
    server.py) que el cliente adjuntó a este turno — nunca se guarda, solo vive
    en `messages` mientras dure la sesión/MAX_HISTORY."""
    messages = _recortar(historial)
    if image:
        content = [
            {"type": "image", "source": {"type": "base64", **image}},
            {"type": "text", "text": texto_usuario or "(foto adjunta)"},
        ]
    else:
        content = texto_usuario
    messages.append({"role": "user", "content": content})
    turno = nuevo_turno(messages)
    funcs = tool_funcs(store, persist_image, persist_fact, turno, buscar_orden, buscar_fichas)
    idioma = _idioma(store)
    cards = []
    # tools ya corridos en este turno — ver los candados de cantidad_sugerida y de otro nombre.
    # Si el cliente contesta una pregunta nuestra, la búsqueda ya se hizo con otro nombre en el
    # turno anterior: el candado le costaba una llamada extra en cada 2o turno (prueba en vivo).
    usadas = {"search_catalog"} if _contesta_pregunta(messages) else set()

    def cerrar(mensajes, chips, con_cards=(), guia=None, despues=()):
        # Lo que vio el cliente queda en el historial como texto del asistente: el modelo
        # sabe qué se le dijo, y el siguiente mensaje del cliente empieza limpio (sin un
        # tool_result pegado), que es donde _recortar puede cortar.
        messages.append({"role": "assistant",
                         "content": [{"type": "text", "text": "\n".join([*mensajes, *_lineas_guia(guia), *despues])}]})
        return {"messages": list(mensajes), "cards": list(con_cards), "suggestions": list(chips),
                "guia": guia, "despues": list(despues), "historial": messages}

    if log_event:
        await log_event("user_message", query=texto_usuario)

    # Candado de garantía: la ve un empleado, siempre. Ni se llama al modelo.
    if _GARANTIA in _fold(texto_usuario or ""):
        if log_event:
            await log_event("handoff", query=texto_usuario)
        yield cerrar([t.format(contacto=_contacto(store)) for t in _textos(VENDEDOR, store)["garantia"]], [])
        return

    for _ in range(MAX_TURNS):
        message = None
        # Después de consultar_fichas, lo que queda del turno es leer la guía: MODELO_FICHAS. Si esa
        # llamada falla en la API, se repite con el modelo de siempre: un modelo nuevo no debe
        # reiniciarle la conversación al cliente.
        # Solo si alguna consulta trajo páginas: sin páginas no hay guía que leer, y Sonnet cuesta 20x Haiku 5.5
        # (en la prueba en vivo, un turno así se fue a $0.22 leyendo búsquedas web con Sonnet).
        este = MODELO_FICHAS if turno["fichas"] and MODELO_FICHAS else modelo
        # Si el filtro de seguridad de Haiku 5.5 rechaza la llamada (stop_reason "refusal"; no tiene
        # respaldo del lado del servidor), se repite con RESPALDO_RECHAZO, que no tiene ese filtro.
        respaldo = [RESPALDO_RECHAZO] if model != RESPALDO_RECHAZO else []
        try:
            for intento in dict.fromkeys([este, modelo, *respaldo]):
                try:
                    async for paso in _una_llamada(messages, store, intento):
                        if isinstance(paso, str):
                            yield paso
                        else:
                            message = paso
                except (anthropic.APIStatusError, anthropic.APIConnectionError):
                    if intento == modelo:
                        raise
                    log.exception("falló %s; se repite la llamada con el siguiente modelo", intento)
                    continue
                if message.stop_reason != "refusal":
                    break
                log.warning("rechazo de %s (%s); se repite la llamada con el siguiente modelo", intento or model,
                            getattr(getattr(message, "stop_details", None), "category", None))
        # MC.3 — cadena tipada. El orden importa: RateLimitError y BadRequestError
        # son subclases de APIStatusError, van antes.
        except anthropic.RateLimitError:
            yield _fallo("Hay mucha demanda ahorita, dame unos segundos y vuelve a preguntar.", historial)
            return
        except anthropic.APIConnectionError:
            yield _fallo("Se me trabó la conexión, ¿me repites la pregunta?", historial)
            return
        except anthropic.BadRequestError:
            log.exception("BadRequestError en un turno — se resetea la sesión")
            paso = _fallo("Tuve un problema con esta conversación y la reinicié. ¿Me repites tu pregunta?", historial)
            paso["reset"] = True
            yield paso
            return
        except anthropic.APIStatusError:
            log.exception("APIStatusError en un turno")
            yield _fallo("Algo falló de mi lado. Intenta de nuevo en un momento.", historial)
            return

        if message.stop_reason == "refusal":
            # Ni el respaldo contestó. No se guarda: puede venir vacío, y un mensaje vacío del
            # asistente es un 400 en cada turno siguiente de la conversación.
            break

        messages.append({"role": "assistant",
                         "content": message.model_dump(mode="json", exclude_none=True)["content"]})

        if message.stop_reason == "pause_turn":
            continue
        if message.stop_reason != "tool_use":
            # Con tool_choice "any" no debería pasar (max_tokens a media llamada, p. ej.).
            # Lo que haya escrito no se manda: no es de ningún tool.
            break

        results, new_cards, eventos, final = await _run_tools(message.content, funcs, usadas, texto_usuario)
        usadas |= {b.name for b in message.content if b.type == "tool_use"}
        messages.append({"role": "user", "content": results})
        if final:
            # Si pregunta, no hay cards: las que pidió en la misma respuesta no se muestran. Solo
            # las que armó el propio tool final (mandar_a_vendedor_con_ficha).
            eventos = [e for e in eventos if e["kind"] != "card_shown"]
            # Sin sku = variante de la guía que la tienda no tiene: demanda que no cubre, no un card_shown.
            eventos += [{"kind": "card_shown", "skus": [c["sku"]]} if c["sku"]
                        else {"kind": "no_en_catalogo", "query": c["nombre"]} for c in final["cards"]]
        if log_event:
            for e in eventos:
                await log_event(**e)
        if final:
            yield cerrar(final["messages"], final["suggestions"], final["cards"], guia=final["guia"],
                         despues=final["despues"])
            return

        # Sin repetir: si una tarjeta de la respuesta se rechazó (aviso de _aviso_de_tarjeta), el modelo vuelve
        # a mandar todas, también las que ya pasaron.
        for c in new_cards:
            if c["sku"] not in {x["sku"] for x in cards}:
                cards.append(c)
        if cards and not any(r["is_error"] for r in results):
            # Con tool_choice "any" el modelo nunca contesta sin tool: con las cards ya
            # listas el turno se cierra aquí, sin volver a llamarlo.
            yield cerrar([INTRO_CARDS[idioma]], CHIPS_CON_TARJETAS[idioma], cards)
            return

        if turno["rechazos"] >= RECHAZOS_ANTES_DEL_RESPALDO and not cards:
            # Haiku insiste en opciones que no están en el catálogo: en vez de reintentar
            # hasta MAX_TURNS, la pregunta abierta de su plantilla -- no nombra ningún producto,
            # y el cliente escribe lo que busca. (Antes eran cards de los primeros resultados sin
            # texto: con "pintura" salió pintura de tráfico.)
            abierta = PLANTILLAS[idioma][turno["plantilla"] or "tipo"][1]
            yield cerrar([abierta], [CHIP_NO_SE[idioma]])
            return

    if cards:
        yield cerrar([INTRO_CARDS[idioma]], CHIPS_CON_TARJETAS[idioma], cards)
        return
    # Ya había elegido una guía y se le acabaron las vueltas (en producción: citas y candados
    # rechazados en cadena): el vendedor + la guía sin citas, no "No pude completar la búsqueda".
    # Sin elegir página pero con fichas en el turno (en producción: buscó productos que la tienda no
    # tiene hasta acabarse las vueltas), la primera que trajo consultar_fichas.
    pag = turno["ficha_elegida"] or next(iter(turno["fichas"]), None)
    if pag:
        log.warning("turno sin terminar; respaldo con la guía %s pág. %s", pag["titulo"], pag["pagina"])
        if log_event:
            await log_event("handoff", query=texto_usuario)
        mensajes, chips, guia = _respaldo_con_ficha(pag, idioma)
        yield cerrar(mensajes, chips, guia=guia)
        return
    log.warning("turno sin terminar: se acabaron las vueltas (%s)", texto_usuario[:80] if texto_usuario else "")
    yield cerrar(["No pude completar la búsqueda. Pregúntale a alguien del piso."], [])
