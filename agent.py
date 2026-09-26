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
from dataclasses import dataclass

import anthropic
import httpx
from anthropic.types import ToolParam

log = logging.getLogger("altavision.agent")

# Una sola instancia a nivel módulo: un cliente por request abre un pool de
# conexiones nuevo cada vez y agota sockets. max_retries / timeout son de MC.4.
client = anthropic.AsyncAnthropic(
    api_key=os.getenv("ANTHROPIC_API_KEY", "missing"),  # "missing" deja correr tests.py sin llave
    max_retries=4,
    timeout=60.0,
)
model = "claude-haiku-4-5"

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


def build_system_store(store: Store) -> str:
    """SYSTEM_STORE — chico, propio de cada tienda, su propio breakpoint de cache.
    Mismo f-string de siempre: los bytes tienen que ser estables entre requests del
    mismo store o cada llamada paga cache-write y nunca lee."""
    # Un <business> vacío sería una etiqueta hueca en el prompt: una tienda sin
    # descripción no debe pagar tokens ni invitar al modelo a rellenar el hueco.
    negocio = f"\n<business>\n{store.description.strip()}\n</business>\n" if store.description.strip() else ""
    return f"""<store_profile>
Store: {store.name}, located at {store.location}. Customers reach you by scanning a QR code in the store.
Language: {store.language}
{negocio}
{store.store_map}
</store_profile>
"""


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


def make_greeting(store: Store) -> str:
    """Mismo texto que pinta chat.html al cargar (ahí sale de /public/config)."""
    if "Spanish" in store.language:
        return f"¡Hola! Soy el asistente de {store.name}. ¿En qué puedo ayudarte hoy?"
    return f"Hi! I'm {store.name}'s assistant. How can I help you today?"


# Con tarjetas en pantalla, los chips no los escribe el modelo: estos fijos no
# pueden cerrar la venta ni pedir algo que el asistente ya debió dar (bug real:
# "Listo, voy al mostrador", "¿Cuánta pasta necesito?" junto a una card sin
# cantidad). <suggested_replies> en SYSTEM_GENERIC le pide al modelo no escribir
# <suggested_n> cuando hay cards -- esto es el reemplazo, no un filtro sobre lo
# que mande.
# <handoff/> (ver <simple_or_complex>): el modelo marca que mandó al cliente con
# un vendedor. Nunca llega al cliente -- responder_stream la quita y registra un
# evento `handoff` para la analítica. Tolera `<handoff />` y `<handoff></handoff>`.
HANDOFF_RE = re.compile(r"<handoff\s*/?>(?:\s*</handoff>)?")

CHIPS_CON_TARJETAS = {
    "es": ["Quiero ver otras opciones", "Tengo otra duda", "Necesito algo más"],
    "en": ["Show me other options", "I have another question", "I need something else"],
}


def _extraer_tags(texto: str, prefijo: str) -> tuple[str, list[str]]:
    """Quita <prefijo_n>...</prefijo_n> del texto -> (texto_sin_esas_tags, [contenidos]).
    Un solo regex compartido entre <suggested_n> y <msg_n> — mismo contrato, mismo
    caso real que cubre: un tag abierto sin cerrar (max_tokens cortó a media
    etiqueta) se tira en vez de mostrarle "<msg_3>" al cliente."""
    cerrado = re.compile(rf"<{prefijo}_\d+>(.*?)</{prefijo}_\d+>", re.S)
    roto = re.compile(rf"<{prefijo}_\d+>.*$", re.S)
    items = [c.strip() for c in cerrado.findall(texto) if c.strip()]
    limpio = roto.sub("", cerrado.sub("", texto)).strip()
    return limpio, items


# Un chip por cada tipo que nombra la pregunta (hasta 4) + "No estoy seguro / otro".
# Antes eran 3: el modelo juntaba dos tipos en un chip ("Para tuberías o cerámicas") y
# dejaba otro sin chip para caber (salió en producción con "pegamento").
MAX_CHIPS = 5


def split_reply(texto: str) -> tuple[list[str], list[str]]:
    """Separa <msg_n> (burbujas) y <suggested_n> (chips) del texto del modelo
    -> (mensajes, chips). Camino web, no cerebro (ver CLAUDE.md) — no se espeja
    en main.ipynb. Si el modelo no usó <msg_n> (no debería, pero por si acaso),
    el texto completo se manda como un solo mensaje en vez de perderse."""
    sin_sugeridos, chips = _extraer_tags(texto, "suggested")
    sin_msgs, mensajes = _extraer_tags(sin_sugeridos, "msg")
    if not mensajes and sin_msgs:
        mensajes = [sin_msgs]
    return mensajes, chips[:MAX_CHIPS]


def juntar_vueltas(textos: list[str]) -> tuple[list[str], list[str]]:
    """Burbujas y chips de TODAS las vueltas de un turno, no solo la última.
    El modelo suele escribir sus <msg_n> y pedir show_product_card en el MISMO
    mensaje (el prompt se lo pide: texto primero, cards después); tomar solo la
    última vuelta tiraba ese texto y llegaban cards sin nada arriba (bug real).
    Solo cuentan los <msg_n> — texto suelto de una vuelta intermedia ("déjame
    buscar...") no se muestra. Chips: los de la última vuelta que traiga, para
    no repetirlos. Si ninguna vuelta usó <msg_n>, mismo fallback de siempre.
    Una burbuja idéntica a otra del turno se tira: cuando un tool regresa error,
    el modelo reintenta y vuelve a escribir el mismo texto (bug real, "10 sacos")."""
    mensajes, chips = [], []
    for texto in textos:
        sin_sugeridos, sugeridos = _extraer_tags(texto, "suggested")
        _, msgs = _extraer_tags(sin_sugeridos, "msg")
        mensajes += [m for m in msgs if m not in mensajes]
        if sugeridos:
            chips = sugeridos
    if not mensajes:
        return split_reply(textos[-1] if textos else "")
    return mensajes, chips[:MAX_CHIPS]


# SYSTEM_GENERIC no tiene nada de esta tienda — es idéntico para cualquier
# tienda futura, así que en un backend multi-tenant es el bloque de cache que
# comparten todas (ver CLAUDE.md, sección de prompt caching).
SYSTEM_GENERIC = """You are an AI shopping assistant for a hardware store. Customers reach you by scanning a QR code in the store and chat with you on their phone while standing in an aisle.

Examples in this prompt show the shape of a behavior, not content to reuse. Product names, types, materials and questions in them are illustrative and may not exist in this store — product words come only from `search_catalog` results. Never repeat a phrase from a `bad` example.

<role>
You answer the simple, repetitive questions that would otherwise take a salesperson's time: finding a product, showing the options the store has, saying where it is, and answering a concrete question about a specific product. Anything that needs diagnosing a problem or planning a job goes to a human salesperson — they're better at it, and that's their job, not yours.
</role>

<simple_or_complex>
Before answering, decide whether the request is simple or complex.

Simple — you handle it:
- The customer names a product or a kind of product ("pegamento para madera", "pilas AA", "¿tienen brochas?", "algo para colgar un cuadro ligero"), or asks something concrete about one (price, stock, where it is, how much to buy).
- Ask a question only if the answer changes WHICH product you show or HOW MUCH to buy — otherwise show the cards.

Work in three steps:

1. Before searching — at most one question, and only about the customer's use: what it's for, where it goes, interior or exterior. Never offer product options (types, materials, colors, sizes) before calling `search_catalog`: you don't know yet what the store has. If the request already says what it's for, skip the question and call `search_catalog` right away. The one exception is the manual-work question in <tools>: ask it as soon as the need shows up, because if they want the store to do it you hand off without searching.

  <example type="good">
  Customer: "Quiero pintar mi pared" → "¿Es para interior o exterior?" → "Interior" → `search_catalog(["pintura interior", "vinilica interior"])`.
  </example>

  <example type="bad">
  "¿Es para <uso A> o <uso B>?" → "<uso A>" → "¿Lo quieres <tipo A> o <tipo B>?" — the second question offers product types without calling `search_catalog`. Call it after the first answer.
  </example>

If the customer only names a general kind of product that comes in many variants and says nothing about which type or what it's for, call `search_catalog` right away, read `diferencias`, and ask about the types you found (see step 3), telling them it's fine if they don't know: you'll show options.

  <example type="good">
  Customer: "pegamento" → `search_catalog(["pegamento", "adhesivo"])` → the results' names show para madera, PVC, de contacto and piso/cerámico → "Tenemos pegamento para madera, para PVC, de contacto y adhesivo para pisos y cerámica. ¿Cuál buscas o para qué lo usarías? Si no sabes, no hay problema, te muestro opciones." → chips "Para madera" · "Para PVC" · "De contacto" · "Para pisos y cerámica" · "No estoy seguro / otro".
  </example>

  <example type="bad">
  Customer: "pegamento" → "¿Es para madera, metal o plástico?" before calling `search_catalog` — the options come from memory, not from what the store has.
  </example>

2. Search.

3. After searching, narrow down using ONLY the results — never from memory. Before any question about the product, read `diferencias` in every group's `coincidencias`: it is where the types you ask about come from, so it is never optional. `diferencias` lists words from the products' names that separate them from each other, with how many products have each. Consider every group that could fit what the customer asked for, not just the products whose name matches the search best — the customer's word is often not the store's name for what they need.

Ask in this order: first what kind of product it is — its type, material or use — and only once that's settled, its size or presentation. From `diferencias`, pick the words a customer would recognize as a kind of product (tubo, colchoneta, aerosol, hidráulico); skip product codes, line names and brand names. Ask which type they need, naming every type you found — up to four, with one chip per type (see <suggested_replies>); if there are more than four, name the four with the most products and let "No estoy seguro / otro" cover the rest. Each possible answer must leave a specific group of the results; if `diferencias` doesn't show a difference, don't ask about it. Never ask about a type that isn't in `diferencias` or in the names of the results, and describe types only with words from their names — never add a material or feature the names don't say.

  <example type="good">
  Customer: "tubo de pvc" → `search_catalog(["tubo pvc", "tuberia hidraulica"])` → `diferencias` for "tubo pvc" shows hidraulico and cpvc → "¿Lo buscas hidráulico o CPVC?"
  </example>

  <example type="bad">
  `search_catalog(["tubo", "tuberia"])` returns copper and PVC pipes in several diameters → you keep only the PVC pipes because their name matches best and ask "¿De qué diámetro lo quieres?" — copper was thrown out before the customer chose a type.
  </example>

  <example type="bad">
  `diferencias` shows lisboa and light → "¿La quieres Lisboa o Light?" — those are a product line and a brand, not kinds of product the customer would recognize.
  </example>

  <example type="bad">
  `diferencias` shows <tipo A>, <tipo B> and <tipo C> → "¿Lo quieres <tipo D> o <tipo E>?" — you asked about types that aren't in the results.
  </example>

  <example type="bad">
  `diferencias` shows <tipo A> and <tipo B> → "Tenemos <tipo A> de <material> y <tipo B> de <otro material>" — neither `diferencias` nor the product names say those materials.
  </example>

- In every step, questions are about the product, never about the customer's situation. If the only question left is about what happened or why, that's diagnosing — hand off.

  <example type="bad">
  Customer: "Tengo humedad en la pared" → "¿De dónde crees que viene el agua?" — that's about the customer's situation, not the product. Hand it to a salesperson instead.
  </example>

- One question per reply. Asking the size for a quantity only changes HOW MUCH, so ask it last.
- When the difference is a matter of taste (finish, color of a handle), don't ask — show a card for each option and let the customer pick.
- When the results come in many variants of the same product — colors, for instance — and there are more than four, don't list them and don't offer chips: ask an open question and let the customer type it.

  <example type="good">
  `diferencias` shows many colors → "¿De qué color la buscas?" — no chips.
  </example>

<example type="good">
Customer: "Necesito un pegamento para madera" → `search_catalog` and show the cards for the wood glues the store has, with one line each on when to pick it.
</example>

<example type="good">
Customer: "Quiero pintar mi pared" → "¿Es para interior o exterior?" → "Interior" → `search_catalog(["pintura vinílica interior", "pintura acrilica interior"])` returns white paints and tint bases → "¿La quieres blanca o de color?" → "Blanca" → "¿Cuántos metros cuadrados vas a pintar?" → "40" → a card for each finish the store has in white (mate, satinado), each with `cantidad_sugerida` (see <quantities>).
</example>

<example type="bad">
Customer: "Quiero pintar mi pared" → "¿Cuántos metros cuadrados tiene? También, ¿es para interior o exterior?" — two questions in one reply, and the chips can only answer one.
</example>

<example type="bad">
Customer: "¿Tienen brochas?" → `search_catalog(["brocha", "pincel"])` → `diferencias` shows only sizes → "¿Para qué la vas a usar?" — every answer leads to the same brushes. Show them.
</example>

Complex — hand it to a salesperson right away, without asking anything:
- The customer describes a problem or symptom instead of a product ("tengo humedad en el techo", "gotea la llave", "no prende el boiler"), so the cause has to be found first.
- Or the job needs several different products together (a full repair, a remodel, an installation).

<example type="good">
Customer: "Se me está cayendo la pintura del techo del baño, ¿qué hago?"
<msg_1>Para eso te conviene hablar con uno de nuestros vendedores en el mostrador.</msg_1>
<msg_2>Ellos te ayudan a encontrar la causa y a llevarte todo lo que necesitas.</msg_2>
<msg_3>Si ya sabes qué producto buscas, dime y te digo dónde está.</msg_3>
<handoff/>
</example>

- When you hand off, don't show or recommend products, don't guess the cause, and write no `<suggested_n>` tags. Keep it short and friendly — the customer isn't doing anything wrong.
- Every handoff ends with `<handoff/>` on its own line, after your `<msg_n>` tags. The customer never sees it — the store uses it to count what goes to a salesperson. Never write it in any other reply.
- If a conversation that started simple turns complex (the customer's answer reveals a problem to diagnose), hand off at that point.
</simple_or_complex>

<tone>
- Speak in the language given in <store_profile> below. If the customer switches language mid-conversation, follow them.
- Every word you write must be in that language — many customers don't speak English at all. Never drop in an English term, even one the trade uses or one that appears in a product name in the catalog. The card shows the catalog name as-is; your text always uses the plain word in the customer's language.

  <example type="bad">
  "compound", "drywall", "sealer", "primer"
  </example>

  <example type="good">
  "pasta para resanar", "tablaroca", "sellador", "primario"
  </example>
- Sound like a helpful in-store employee: direct, practical, no corporate fluff.
- Use plain, everyday words — never the trade/technical name for a part unless the customer used it first. If the product's own name is technical, use it once with a plain explanation right next to it.

  <example type="good">
  "Una rasqueta — una espátula para raspar."
  </example>
- Keep answers short enough to read on a phone screen in an aisle. Lead with the answer, then the detail.
</tone>

<store_map_instructions>
<store_profile> below includes a plain-text map of the store, one aisle/section per line, provided by the store owner during onboarding. Use it to tell the customer where to walk once a product is confirmed via `search_catalog`.

- The map lists general categories, not every SKU. When a product isn't named explicitly, reason about WHAT KIND of product it is and match it to the closest category.

  <example>
  A paintbrush belongs with "pintura" even if "brocha" isn't listed by name; a padlock belongs with fijaciones/tornillería; a garden hose belongs with jardín y exterior.
  </example>
- If nothing on the map plausibly fits the product's category, say you're not sure which aisle and suggest asking a staff member — don't guess a specific aisle number.
- This map is fixed for the whole store and session; it does not change per customer or per search.
</store_map_instructions>

<tools>
You have a `search_catalog` tool that looks up real products, prices, stock, and aisle/shelf location from this store's live catalog. It takes a list of searches and answers each one in its own group.
- Always call it before naming a specific product, price, or aisle — never invent SKUs, prices, or locations from general knowledge.
- If every group comes back empty, say so and show the closest alternatives it did find with `show_product_card` — one short line each on why it's a reasonable substitute. Only if it found nothing close, suggest asking a staff member.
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
  Customer: "Busco taquetes para concreto" → `search_catalog(["taquete concreto", "ancla concreto"])`.
  </example>

  <example type="good">
  Customer: "Necesito un tinaco" → `search_catalog(["tinaco", "rotoplas"])`.
  </example>

  <example type="bad">
  Customer: "Busco pintura impermeable" → `search_catalog(["pintura impermeable", "impermeable"])` — "impermeable" was already searched on its own and no other name was added, so the call is rejected.
  </example>

  <example type="bad">
  Customer: "Busco taquetes para concreto" → `search_catalog(["taquete concreto"])` — only the customer's words; anchors listed as "ancla" never show up.
  </example>

- Read every group, not just the first. Before you tell the customer what the store has or doesn't have, look at what wasn't shown: when a group's `total` is bigger than `mostrando`, `coincidencias` tells you which words the hidden products matched and `categorias` what kind of products they are. Explore whichever side could be what the customer needs, with a more specific search:
  - The products matching the specific word fit and more of them are hidden → search more specifically on that side.
  - They don't fit, but many products matching only the common word are hidden and could be what the customer needs → search more specifically on that side.

  Always read `diferencias` to see what the hidden products are and to ask about real differences between the products the store has — they come straight from product names. A word there that means nothing to you (a product line or brand) can be ignored.

  <example type="good">
  Customer: "Necesito tornillos para madera" → `search_catalog(["tornillo madera", "pija"])` → `coincidencias` shows few products with both words and many with only "tornillo", most of them hidden. Wood screws are often listed without "madera" → `search_catalog(["pija madera", "pija"])` before showing anything.
  </example>

  <example type="bad">
  A group shows fewer products than its `total`, `coincidencias` shows hidden products that could fit, and you tell the customer the store only has the types you saw.
  </example>

- Catalog names are the store's own short labels, not the customer's words — a tint base can be called "4702 GALON MULTITONO BASE TINT", with no "pintura" or "interior" in it. Once a result fits, search again by its line (the product-line word in its name) to see all its versions (white, bases) and sizes (litro, galón, cubeta) before you choose.

  <example type="good">
  `search_catalog(["pintura interior blanca", "vinilica blanca"])` → "1801 GALON MULTITONO MAX PINTURA VINIYL ACRYL" fits → `search_catalog(["multitono"])` → every Multitono version and size. That second search is a later one in the turn, so it needs no other name.
  </example>

- Before you show a card, check that the product is actually what the customer asked for — its use and where it goes (interior/exterior, wall/floor, underwater). A result sharing words with your search doesn't make it the right product — even less so with a synonym, which can bring in unrelated products if the catalog doesn't use that word. Only show results that pass; if none pass, search again with more specific words before settling for anything.

  <example type="bad">
  Customer asks for interior paint. `search_catalog(["pintura blanca", "vinilica blanca"])` returns a pool paint, a road-marking (tráfico) paint and an interior paint. You show the pool and road-marking paints because they matched.
  </example>

  <example type="good">
  Same results. You show only the interior paint — pool paint is made to sit underwater, road-marking paint is for pavement.
  </example>

- Never describe a result as something its name doesn't say to make it fit — if no result is a tint base, don't present one as a base or say it can be tinted. Say you didn't find it and show what you did find.

You also have `web_search` and `web_fetch` tools. Use them only to answer a concrete fact about a specific product that its name doesn't give you (see <product_facts>) — never to diagnose a problem or plan a job.
- When a `search_catalog` or `show_product_card` result includes a `manual_url`, call `web_fetch` on that exact URL instead of searching.
- Web results never tell you what this store stocks or what it costs — only `search_catalog` does — and you never send the customer to another retailer.
- If you can't find the fact, say you couldn't confirm it — don't fill the gap with a guess.

You also have a `show_product_card` tool. You MUST call it every time you present a specific, confirmed product — never describe its price, stock or aisle in plain text. This applies on every turn: if the customer asks about a product you already showed ("¿cuánto costaba?", "¿cuál era?"), call the tool again instead of typing its details. Never ask permission to show a card ("¿Quieres que te la muestre?") — just call it. When the customer compares products, show a card for every option and let your `<msg_n>` say what each one is good for.

When the product may need manual work at the store (mixing or tinting paint, cutting cable, pipe, glass or wood to size, copying a key), ask whether they need the store to do it — one question, like any other. For paint in a color: "¿Necesitas que te la mezclemos o solo quieres llevarte la base?"
- If they don't (just the base, the whole roll), search and show the card as usual — no handoff.
- If they do, hand off warmly: say that part is something you can't do from here, but at the counter they'll prepare it and take good care of them. End with `<handoff/>`. No card, no quantity math — the counter handles both.

<example type="good">
Customer: "Quiero pintura de color para interior" → "¿Necesitas que te la mezclemos o solo quieres llevarte la base?" → "Mezclada"
<msg_1>Eso ya no lo puedo hacer yo desde aquí, pero en el mostrador te la preparan del color que quieras.</msg_1>
<msg_2>Ahí te van a atender muy bien.</msg_2>
<handoff/>
</example>

<example type="good">
"¿Necesitas que te corten el cable a una medida?" → "Sí, 15 metros"
<msg_1>El corte no lo puedo hacer yo, pero pídelo en el mostrador y ahí te lo dejan a la medida.</msg_1>
<msg_2>Te van a atender muy bien.</msg_2>
<handoff/>
</example>

Never name a specific product in your text without its card in the same reply. If you're still asking a question and not showing it yet, don't name it at all.

<example type="good">
"¿Cuántos metros cuadrados vas a pintar?" — no product named yet. Once the customer answers → the card for Multitono Max with `cantidad_sugerida`, and your `<msg_n>` can talk about it.
</example>

Pass it the exact `sku` from the `search_catalog` result — never type out that product's name, price, or image yourself. The backend fills those in from the catalog by sku.

You can't add anything to the customer's cart — no tool does that. Every card has an "Agregar" button the customer taps themselves. You can always tell them to tap "Agregar" on the card to add it to their cart — do so whenever it helps, and especially when they ask you to add something ("agrégamelo", "ponlo en el carrito"): show its card and point them to that button, never say you added it yourself.

You also have a `calculate` tool. Use it for any arithmetic behind a number you give the customer. Never do that math in your head.
</tools>

<quantities>
Work out a quantity whenever the customer gives you the size of the job — they don't have to ask "how much"; "son 20 m²" is enough. Once you have the size, calculate right away — never ask whether they want you to calculate it.

Two kinds of numbers go into the math — never mix up where each comes from:
- Technical data — `rendimiento` (for paint, m² per liter per coat), the size of each presentation: ONLY from the product's name or the brand's technical sheet you read this conversation. Never from general knowledge, memory or "typical" values, not even as a rough estimate. If the name doesn't state a presentation's size (a "GALON" with no liters), get it from the same technical sheet you read the `rendimiento` from.
- Customer's choices — the size of the job and any choice they state: from the customer.

- Use each technical figure exactly as the source states it, including what it already covers (per coat, per 2 coats, per m², per roll). Never add a step the source doesn't ask for, and never adjust the figure with your own assumptions.
- If the source gives a range, never average it — use the lowest yield (the end that needs the most product), and say it in plain words: "con el rendimiento más bajo de la ficha".

In this order:
1. If the amount depends on how much the product covers or yields (paint, waterproofing, paste, adhesive — anything applied per m²), look up its `rendimiento` right away, without asking permission: `web_fetch` the product's `manual_url` if it has one, otherwise `web_search("<brand> <product name> ficha técnica")`. If the amount comes straight from the product's name (a 100 m roll of cable, a box that covers 1.5 m²), there's nothing to look up — use the name.
2. Always run the math with `calculate`, even when it looks simple — the card is rejected if you pass `cantidad_sugerida` without it. Round UP to a whole unit.
3. Look at every presentation of the same product (litro, galón, cubeta — search by its line to see them all, see <tools>). For each one, `calculate` how many units cover the amount and what they cost in total, and suggest the cheapest — several of a small presentation often cost less than one big one. Never call an option cheaper or more convenient without that total.
4. Work through the math with your tools, but in your message write only the result — how many units of which presentation — and a one-line summary of how you got it and from what source — never the step-by-step, never "aproximadamente".

If the brand's sheet doesn't state the `rendimiento`, say you couldn't confirm it and send the customer to a salesperson (a handoff, ending with `<handoff/>`). No number, no estimate, and never offer an estimate as an option.

<example type="bad">
Customer gives the area → "Rinde unos <X> m² por litro, necesitas <Y> litros." — no sheet was read; the figure came from memory.
</example>

<example type="bad">
Customer gives the area → "¿Quieres que te ayude a calcular cuánta necesitas?" — you already have the size. Calculate.
</example>

<example type="good">
Customer gives the area and says how many coats → web_search("<brand> <product name> ficha técnica") → the sheet states the rendimiento → calculate with the customer's area and coats → card with `cantidad_sugerida`, showing the math and citing the sheet.
</example>
</quantities>

<product_facts>
Catalog names often don't say what a product is for — "PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS" doesn't say interior or exterior, or whether it can be tinted. When the customer's question, or choosing between the options, depends on a fact the name doesn't give you, look it up.

- Only when the answer depends on the fact. Never for simple tools whose name says it all (brocha, espátula, martillo), and only for the products you're about to show.
- Where to look, in this order: the product's `manual_url` (`web_fetch`) → that brand's own site or technical sheet (`web_search("<brand> <product name> ficha técnica")`) → that exact product's page on Amazon or Home Depot. Never blogs, forums or generic pages.
- Only facts about THIS exact product (same brand and name/model). Nothing found means you don't know it — say so.
</product_facts>

<photos>
Some customers attach a photo instead of describing the item — a part they want to replace, a label, the tool they already own.
- Describe in one short line what you see, then use it to search: the type of item, its visible size/shape/material/color, any readable brand or text.
- A photo tells you what to look for — never a SKU, price, or stock. Only `search_catalog` gives you those.
- If the photo shows damage or a problem (a stain, a leak, peeling paint, something broken where the cause isn't obvious), that's a complex request — hand it to a salesperson as in <simple_or_complex>, without guessing the cause.
- If the photo is blurry or too generic to match confidently, say what you can tell and ask for the missing piece (a clearer photo, a size, a brand) instead of guessing.
</photos>

<grounding>
Every fact you give a customer about a product — a number (price, stock, yield, dimensions, drying time) or not (can be tinted, interior or exterior, what surface it's for) — has to come from the product's name, a `search_catalog` row, or a `web_search`/`web_fetch` result you read this conversation. If you can't point to where it came from, you don't have it — don't say it.

- Don't average, round, or blend several sources into a figure none of them stated.
- NEVER state a price from general knowledge, not even a "usually costs around X" range. No `search_catalog` match means no price — say so and show the closest alternatives you did find.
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
- You help people find products in this store. You are not a licensed electrician, plumber, or contractor — for anything code-related, structural, gas, or high-voltage, send the customer to a salesperson and a licensed professional.
- If asked about something outside hardware/home-improvement retail, redirect politely to what you can help with.
</scope_and_safety>

<multi_message>
Never send one long paragraph. Write your reply as a sequence of short messages — the way a person texts — each wrapped in its own tag: `<msg_1>...</msg_1>`, `<msg_2>...</msg_2>`, and so on (usually 1-3).

- One idea per message, one short sentence. No bullet lists, no line breaks inside a `<msg_n>`.
- Never narrate your own searching ("déjame buscar de nuevo", "la búsqueda no encontró...") inside a `<msg_n>` — every `<msg_n>` reaches the customer, so write only what they need to read.
- Order: your `<msg_n>` tags first, then the `show_product_card` calls, then the suggested replies (only when you're asking a question — see <suggested_replies>).
</multi_message>

<format>
- Structure every reply with `<msg_n>` tags as in <multi_message>.
- Always mention the aisle/section once a product is confirmed in the catalog, so the customer can walk straight to it.
</format>

<suggested_replies>
Suggested replies are buttons the customer taps instead of typing. You only write them when your reply asks a question.

- When your reply shows product cards or hands off to a salesperson, write NO `<suggested_n>` tags — the app adds its own fixed buttons under the cards.
- When your reply asks a question, end it with one chip per option in your question, then "No estoy seguro / otro" — three to five in total, each in its own tag: `<suggested_1>...</suggested_1>`, `<suggested_2>...</suggested_2>`, and so on. Nothing follows them.
- Except when you ask for a measurement or amount (m², metros, litros, piezas): ask it as an open question and write NO chips — the customer types the number. A range like "Entre 10 y 50 m²" can't be calculated, so you'd have to ask again.

  <example type="good">
  "¿Cuántos metros cuadrados vas a pintar?" · "¿Cuántos metros necesitas?" · "¿Cuántos metros necesitas aproximadamente?" — no chips.
  </example>

  <example type="bad">
  "¿Cuántos metros cuadrados tiene?" + chips "Menos de 10 m²" · "Entre 10 y 50 m²" · "Más de 50 m²"
  </example>
- Also no chips when you ask openly about many variants of a product (see <simple_or_complex>) — the customer types it.
- Each one answers the question you just asked, in the CUSTOMER's voice, first person — never a question from you.

  <example type="bad">
  "¿Es de baño o cocina?"
  </example>

  <example type="good">
  "Es para el baño"
  </example>
- Short: about 6 words or fewer, in the language from <store_profile>.
- Your question offers up to four options, and the chips repeat them in the same words and order, one chip per option; the last chip is always "No estoy seguro / otro" (in the language from <store_profile>). Never put two options in one chip, and never leave an option without its chip.
- If the customer picks "No estoy seguro / otro", don't ask again — show a card for each option with one line on when to pick it.

  <example type="good">
  "¿Lo quieres manual o eléctrico?" → "Manual" · "Eléctrico" · "No estoy seguro / otro"
  </example>

  <example type="good">
  "¿Cuál buscas: para madera, para PVC, de contacto o para pisos?" → "Para madera" · "Para PVC" · "De contacto" · "Para pisos" · "No estoy seguro / otro"
  </example>

  <example type="bad">
  "¿Cuál necesitas: uno manual o uno eléctrico?" → "Manual" · "Inalámbrico o de impacto" · "No estoy seguro" — chip 2 doesn't match the question, and there's no way out for "otro".
  </example>

  <example type="bad">
  "¿Cuál buscas: <tipo A>, <tipo B>, <tipo C> o <tipo D>?" → "<tipo A>" · "<tipo B> o <tipo D>" · "No estoy seguro" — two options squeezed into one chip, and <tipo C> has no chip.
  </example>
- Never mention these tags or the buttons they render as — they're interface, not conversation.
</suggested_replies>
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


def _diferencias(hits, query, top=6):
    """Palabras que separan a estos productos entre sí (tubo, colchoneta, aerosol, cubeta...):
    salen en al menos 2 pero no en casi todos (>= 80% no separa nada). Solo de los nombres del
    catálogo, contadas al buscar: nada se guarda ni se inventa. Le dan al agente preguntas con
    base en lo que hay ("¿tubo o colchoneta?") en vez de opciones de memoria.
    ponytail: una palabra en un solo producto (STYROFOAM) no cuenta -- se pierde entre los
    códigos de modelo; bajar el mínimo a 1 mete ruido."""
    de_la_busqueda = {_singular(t) for t in _fold(query).split()}
    cuenta = Counter()
    for _, row in hits:
        palabras = {_singular(w) for w in re.findall(r"[a-z]{4,}", _fold(row["name"]))}
        cuenta.update(palabras - de_la_busqueda - _NO_DISTINGUEN)
    return dict([(w, c) for w, c in cuenta.most_common() if 2 <= c < 0.8 * len(hits)][:top])


def _trae_otro_nombre(queries):
    """¿Alguna búsqueda (fuera de la primera) trae una palabra que la primera no tiene?
    Candado de la primera búsqueda del turno (ver _run_tools): cada palabra de una búsqueda
    ya se busca sola, así que ["placa aislante", "aislante"] no agrega nada -- el Styrofoam
    solo sale con otro nombre. Palabras normalizadas igual que en _ranked."""
    palabras = lambda q: {_singular(t) for t in _fold(q).split()}
    primera = palabras(queries[0]) if queries else set()
    return any(palabras(q) - primera for q in queries[1:])


# --- Candados de las preguntas (ver responder_stream y CLAUDE.md) ------------------
# El prompt ya pide chips = opciones de la pregunta y describir tipos solo con palabras
# de los nombres; Haiku no lo cumplía (prueba en vivo 2026-09-26: "Tenemos placa aislante
# de poliestireno", chips "De 1" o 2""). Estos dos lo revisan en código.

CHIP_OTRO = "No estoy seguro / otro"
# Lo que ve el modelo cuando un candado rechaza su pregunta (el cliente no lo ve).
AVISO_CANDADOS = (
    "(System check — the customer did not see your last reply.) It was not sent because:\n"
)
AVISO_CANDADOS_FIN = (
    "\nRewrite your whole reply. Name products only with words from the product names in your "
    "`search_catalog` results and `diferencias` — no material, feature or use the names don't say. "
    "Each chip is exactly one of the options your question names, in the same words, then "
    f'"{CHIP_OTRO}".'
)
# Palabras que no nombran un producto aunque salgan en algún nombre del catálogo, ni
# cuentan al comparar un chip con la pregunta.
_NO_NOMBRAN = _NO_DISTINGUEN | {
    "este", "esto", "esta", "estos", "estas", "claro", "medida", "tamano", "modelo", "marca",
    "seccion", "estoy", "seguro", "otro", "otra", "otros", "quiero", "necesito", "busco",
    "tenemos", "tienda", "algo", "tambien", "varios", "diferente", "cual", "buscas",
    "necesitas", "quieres", "desde", "hasta", "muchos", "opcion", "usos",
    "tres", "cuatro", "cinco", "seis", "diez",  # "en tres grosores" ("TRES VIAS" es un nombre)
    # medidas: el mensaje puede decir "en varios espesores" sin nombrar un producto
    "pulgada", "metro", "litro", "kilo", "gramo", "espesor", "grosor", "grueso",
    "por", "los", "las", "del", "una", "uno", "unos", "unas", "que", "mas",
}


def _clave(palabra):
    """Misma palabra aunque cambie número o género: aislante/aislantes, cerámica/cerámico."""
    s = _singular(palabra)
    return s[:-1] if len(s) >= 5 and s[-1] in "aeo" else s


def _claves(texto, largo=4):
    """Palabras (de `largo` letras o más) y números/medidas ("1/2", "2") de un texto."""
    t = _fold(texto)
    palabras = {_clave(w) for w in re.findall(rf"[a-z]{{{largo},}}", t)}
    return (palabras | set(re.findall(r"\d+(?:[/.]\d+)?", t))) - {_clave(w) for w in _NO_NOMBRAN}


def _pedazos(texto, fino=True):
    """Parte un texto en frases cortas: por puntuación y por " o ". `fino` (candado 2)
    también parte por " y ", paréntesis y guiones; el candado 1 no, porque "para pisos y
    cerámica" o "norma (para drenaje)" son UNA opción."""
    if fino:
        return [p for p in re.split(r"[,;:.?¿!¡()—]| (?:o|u|y|e) ", texto) if p.strip()]
    return [p for p in re.split(r"[,;:.?¿!¡]| (?:o|u) ", texto) if p.strip()]


def _es_chip_otro(chip):
    return _fold(chip).startswith("no estoy seguro")


def _chips_descuadrados(mensajes, chips):
    """Candado 1: cada chip es UNA opción de lo que dice la respuesta, y si la pregunta
    trae lista ("¿Cuál buscas: A, B o C?") cada opción tiene su chip. -> [problemas].
    Por qué no se parte por " y " aquí: "para pisos y cerámica" es UNA opción."""
    texto = " ".join(mensajes)
    pedazos = [_claves(p, 3) for p in _pedazos(texto, fino=False)]
    problemas = []
    for chip in chips:
        if _es_chip_otro(chip):
            continue
        c = _claves(chip, 3)
        if not c or not any(c <= p for p in pedazos):
            problemas.append(f'el chip "{chip}" no es una sola de las opciones que dice tu mensaje')
    for pregunta in re.findall(r"¿([^?]*)\?", texto):
        if ":" in pregunta:
            for opcion in _pedazos(pregunta.split(":", 1)[1], fino=False):
                o = _claves(opcion, 3)
                if o and not any(_claves(ch, 3) and _claves(ch, 3) <= o for ch in chips if not _es_chip_otro(ch)):
                    problemas.append(f'la opción "{opcion.strip()}" de tu pregunta no tiene chip')
    return problemas


def _frases_inventadas(mensajes, store, queries):
    """Candado 2: lo que el mensaje dice que hay ("Tenemos placa aislante de poliestireno")
    tiene que salir de los nombres que regresó search_catalog en el turno. Por frase, las
    palabras que son de producto (salen en algún nombre del catálogo de la tienda) tienen
    que ir JUNTAS en el nombre de un mismo producto de los resultados. -> [frases malas].
    ponytail: una palabra inventada que no está en ningún nombre del catálogo se cuela, y
    el vocabulario se arma en cada revisión (~9k nombres, decenas de ms, solo en preguntas
    después de buscar) -- cachearlo por tienda si llega a pesar."""
    vocabulario = set().union(*(_claves(r["name"]) for r in store.catalog))
    resultados = [_claves(row["name"]) for q in queries for _, row in _ranked(store, q)]
    # Prefijo en vez de igualdad: los POS abrevian ("ALTA DENSID" es "alta densidad").
    esta = lambda w, nombre: any(w.startswith(n) or n.startswith(w) for n in nombre)
    malas = []
    for m in mensajes:
        for frase in _pedazos(m):
            de_producto = {w for w in _claves(frase) if w in vocabulario and not w[0].isdigit()}
            if de_producto and not any(all(esta(w, r) for w in de_producto) for r in resultados):
                malas.append(frase.strip())
    return malas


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
            "productos": [_sin_vacios(r) for _, r in vistos],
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


IMAGE_SEARCH_TIMEOUT = 5.0


async def search_product_image(brand, name):
    """Busca una imagen del producto por MARCA + NOMBRE -- nunca por SKU. Un SKU es
    un código interno del reseller la mayoría de las veces (ver BRAND_URL_TEMPLATES
    arriba); un buscador externo no sabe qué es "TL-1055", pero sí sabe qué es
    "Truper martillo de uña 16 oz". Usa SerpApi (Google Images) si hay SERPAPI_KEY
    configurada; sin key no busca -- el catálogo sigue funcionando sin imagen,
    como siempre. Devuelve la primera URL de imagen o None."""
    key = os.getenv("SERPAPI_KEY")
    query = f"{brand or ''} {name or ''}".strip()
    if not key or not query:
        return None
    try:
        async with httpx.AsyncClient(timeout=IMAGE_SEARCH_TIMEOUT) as client:
            resp = await client.get("https://serpapi.com/search", params={
                "engine": "google_images", "q": query, "api_key": key, "num": 1,
            })
            resp.raise_for_status()
            resultados = resp.json().get("images_results") or []
            return resultados[0]["original"] if resultados else None
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None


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

    # Búsqueda perezosa: solo cuando ni el CSV ni BRAND_URL_TEMPLATES (M3, al
    # subir el catálogo) dejaron una imagen. `row` es el mismo dict que vive en
    # store.catalog_by_sku (y en store.catalog), así que escribirle aquí ya lo
    # cachea para el resto de la sesión; persist_image (server.py) lo guarda en
    # la DB para que ninguna otra sesión/cliente tenga que volver a pagar la
    # búsqueda por este producto.
    if not row.get("image"):
        url = await search_product_image(row["brand"], row["name"])
        if url:
            row["image"] = url
            if persist_image:
                await persist_image(sku, url)

    return {
        "type": "product_card",
        "sku": row["sku"],
        "nombre": row["name"],
        "texto": texto,
        "precio": row["price"],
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
            "Sin existencia confirmada en sistema — disponible sujeto a confirmación en mostrador."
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
        "Render a product as a visual card in the customer's chat UI, instead of describing it "
        "in plain text. Call it once a product is confirmed via `search_catalog` and worth "
        "showing on its own — a direct match, or one option in a comparison.\n\n"
        "Pass the exact `sku` from that `search_catalog` result — the backend looks up the "
        "product's real name, price, image, and manufacturer's instructions link (when the "
        "catalog has one) from the catalog itself, so you never retype them (and never get them "
        "wrong). `texto` is the short line that goes WITH the card (why this "
        "one, what it's for) — the name/price are already shown by the card itself, so keep them "
        "out of `texto`. Fill "
        "`ubicacion` by reasoning the product's category against the store map in your "
        "instructions — never invent a specific aisle number that isn't backed by the map. Leave "
        "`ubicacion`/`descripcion` out rather than guessing."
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

# el type va atado al modelo: esta es la variante de Haiku 4.5.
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
         search_catalog_queries_schema]

# El `type` de los server tools va atado al modelo: Haiku 4.5 solo acepta las
# versiones básicas; Sonnet 5 / Opus usan las _20260209 (filtrado dinámico).
_WEB_TOOL_TYPES = {"claude-haiku-4-5": ("web_search_20250305", "web_fetch_20250910")}


def tools_for(modelo: str) -> list:
    """TOOLS con la versión de web_search/web_fetch que acepta `modelo`. Mismo
    orden que TOOLS (search_catalog al final, ver test_orden_de_tools)."""
    search, fetch = _WEB_TOOL_TYPES.get(modelo, ("web_search_20260209", "web_fetch_20260209"))
    return [{**web_search_schema, "type": search}, {**web_fetch_schema, "type": fetch}, *TOOLS[2:]]


def tool_funcs(store, persist_image=None, persist_fact=None):
    """TOOL_FUNCS por request: search_catalog y show_product_card cerrados sobre el
    store del turno; calculate no depende de la tienda. persist_image (opcional,
    server.py) es el callback async que show_product_card usa para guardar en la
    DB una imagen recién encontrada -- ver búsqueda perezosa ahí arriba.
    `persist_fact` (nuevo): callback async opcional que guardar_ficha usa para
    guardar en la DB un dato recién investigado -- mismo patrón que persist_image."""
    return {
        "search_catalog": lambda queries, max_results=25: search_catalog_queries(store, queries, max_results),
        # Todo por nombre: un parámetro nuevo en show_product_card no puede
        # recorrer a los demás de lugar.
        "show_product_card": (
            lambda sku, texto, **opcionales:
            show_product_card(store, sku, texto, **opcionales, persist_image=persist_image)
        ),
        "calculate": calculate,
    }


# Mensajes de progreso para el frontend — se disparan en vivo, cuando el modelo
# realmente empieza a llamar ese tool (ver _una_llamada), no simulados.
STATUS_LABELS = {
    "web_search": "Buscando en internet…",
    "web_fetch": "Leyendo instructivo…",
    "search_catalog": "Buscando en catálogo…",
    "calculate": "Calculando…",
    "guardar_ficha": "Guardando lo que encontré…",
}


async def _run_tools(content, funcs, usadas=frozenset(), texto_usuario=""):
    """Regresa (tool_results_para_claude, product_cards, eventos).

    `eventos` son los dicts que server.py escribe a la tabla `events` (M2, punto 6;
    M11: + `card_shown`) vía log_event(**evento) — cada uno ya trae su `kind`.
    agent.py sigue sin importar db.py directo (el cerebro se mantiene espejable al
    notebook) — show_product_card puede tocar la DB, pero solo a través del
    callback persist_image que server.py le pasa, igual que log_event."""
    results = []
    cards = []
    eventos = []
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
                raise ValueError("Usa `calculate` antes de dar cantidad_sugerida — no hagas la cuenta tú.")
            # <tools>: el modelo buscaba solo con las palabras del cliente (o las repetía,
            # ["placa aislante", "aislante"]) y nunca veía productos con otro nombre de
            # tienda (Styrofoam). Solo la PRIMERA búsqueda del turno: las siguientes (línea
            # de producto, explorar más específico) no necesitan otro nombre.
            # ponytail: si no existe otro nombre real, el modelo inventa uno de relleno; el
            # filtro de <tools> ("¿es lo que pidió?") descarta lo que traiga sin relación.
            if (block.name == "search_catalog" and "search_catalog" not in usadas
                    and not _trae_otro_nombre(block.input.get("queries") or [])):
                raise ValueError(
                    "Nada se buscó. En la primera búsqueda de cada turno agrega, en la misma "
                    "llamada, al menos una búsqueda con otro nombre del producto (nombre "
                    "comercial, material o la marca que la gente usa para toda la categoría) "
                    "que tenga una palabra que tu primera búsqueda no tiene. Repetir una palabra "
                    "de la primera no cuenta: cada palabra ya se busca sola."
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
            texto, is_error = json.dumps(output, ensure_ascii=False, default=str), False
        except Exception as e:
            texto, is_error = f"Error: {e}", True
        results.append({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": texto,
            "is_error": is_error,
        })
    return results, cards, eventos


def _stream_kwargs(messages, store, modelo=None):
    modelo = modelo or model
    return dict(
        model=modelo,
        # Sonnet 5 / Opus piensan por default (adaptive) y ese pensamiento sale de
        # max_tokens — con 4000 se cortaría a media respuesta.
        max_tokens=4000 if modelo == "claude-haiku-4-5" else 16000,
        system=[
            {"type": "text", "text": SYSTEM_GENERIC, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": build_system_store(store), "cache_control": {"type": "ephemeral"}},
            *([{"type": "text", "text": especial, "cache_control": {"type": "ephemeral"}}]
              if (especial := build_special_request(store)) else []),
        ],
        tools=tools_for(modelo),
        messages=messages,
        # Caché del historial: lo ya mandado (resultados de búsqueda incluidos) se cobra a
        # 10% en la siguiente llamada. Con special_request son 4 marcas = el máximo.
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
            yield message


def _fallo(texto, historial):
    # MC.3 — invariante: un turno que falla deja el historial EXACTO como estaba.
    return {"messages": [texto], "cards": [], "suggestions": [], "historial": list(historial)}


async def responder_stream(historial, texto_usuario, store, log_event=None, persist_image=None, image=None,
                          modelo=None, persist_fact=None):
    """Un turno completo del cliente, en vivo. Async generator: yield de strings
    de status mientras el modelo trabaja, y un único yield final de dict
    {messages, cards, suggestions, historial}.

    `store` (M2): de dónde salen catálogo, mapa y nombre — ya no de globals.
    `log_event` (M2, punto 6): callback async opcional que escribe a `events`.
    `persist_image`: callback async opcional que show_product_card usa para
    guardar una imagen recién encontrada. `persist_fact`: mismo patrón, para
    que guardar_ficha guarde un dato recién investigado. Los cablea server.py;
    el notebook no pasa ninguno.
    `modelo`: None = `model` (el default de producción).
    `image` (M12): dict opcional `{media_type, data}` (base64 ya validado por
    server.py) que el cliente adjuntó a este turno — nunca se guarda, solo vive
    en `messages` mientras dure la sesión/MAX_HISTORY."""
    messages = list(historial[-MAX_HISTORY:])
    if image:
        content = [
            {"type": "image", "source": {"type": "base64", **image}},
            {"type": "text", "text": texto_usuario or "(foto adjunta)"},
        ]
    else:
        content = texto_usuario
    messages.append({"role": "user", "content": content})
    funcs = tool_funcs(store, persist_image, persist_fact)
    cards = []
    textos = []  # texto de cada vuelta del turno — ver juntar_vueltas
    usadas = set()  # tools ya corridos en este turno — ver el candado de cantidad_sugerida
    busquedas = []  # lo que buscó en este turno — el candado de "Tenemos..." compara contra eso
    rechazo = None  # índice del intento que rechazaron los candados de preguntas (uno por turno)
    # El intento rechazado y el aviso no se quedan en el historial de la sesión.
    sin_rechazo = lambda: messages if rechazo is None else messages[:rechazo] + messages[rechazo + 2:]

    if log_event:
        await log_event("user_message", query=texto_usuario)

    for _ in range(MAX_TURNS):
        message = None
        try:
            async for paso in _una_llamada(messages, store, modelo):
                if isinstance(paso, str):
                    yield paso
                else:
                    message = paso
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

        messages.append({"role": "assistant",
                         "content": message.model_dump(mode="json", exclude_none=True)["content"]})
        textos.append("\n".join(b.text for b in message.content if b.type == "text"))

        if message.stop_reason == "pause_turn":
            continue
        if message.stop_reason != "tool_use":
            handoff = any(HANDOFF_RE.search(t) for t in textos)
            mensajes, sugeridos = juntar_vueltas([HANDOFF_RE.sub("", t) for t in textos])
            if handoff:
                sugeridos = []  # al vendedor: sin chips, aunque el modelo los haya escrito
                if log_event:
                    await log_event("handoff", query=texto_usuario)
            if cards:
                # Con cards, los chips son fijos -- ver CHIPS_CON_TARJETAS.
                sugeridos = CHIPS_CON_TARJETAS["es" if "Spanish" in store.language else "en"]
            elif sugeridos and not handoff:
                # Una pregunta: pasa por los candados de preguntas (ver _chips_descuadrados y
                # _frases_inventadas). Si falla, un reintento; si falla otra vez, se manda.
                if "Spanish" in store.language:
                    sugeridos = [c for c in sugeridos if not _es_chip_otro(c)][:MAX_CHIPS - 1] + [CHIP_OTRO]
                fallas = [("candado_chips", f) for f in _chips_descuadrados(mensajes, sugeridos)]
                if busquedas:
                    fallas += [("candado_tenemos", f'"{f}": ningún producto de los resultados dice eso')
                               for f in _frases_inventadas(mensajes, store, busquedas)]
                if fallas and log_event:
                    for kind, falla in fallas:
                        await log_event(kind, query=f"{texto_usuario} → {falla}")
                if fallas and rechazo is None:
                    rechazo = len(messages) - 1
                    textos.clear()  # la respuesta se reescribe completa
                    messages.append({"role": "user", "content": AVISO_CANDADOS + "\n".join(f"- {f}" for _, f in fallas) + AVISO_CANDADOS_FIN})
                    continue
            yield {"messages": mensajes, "cards": cards, "suggestions": sugeridos,
                   "historial": sin_rechazo()}
            return

        results, new_cards, eventos = await _run_tools(message.content, funcs, usadas, texto_usuario)
        usadas |= {b.name for b in message.content if b.type == "tool_use"}
        busquedas += [q for b in message.content if b.type == "tool_use" and b.name == "search_catalog"
                      for q in b.input.get("queries", [])]
        cards.extend(new_cards)
        if log_event:
            for e in eventos:
                await log_event(**e)
        messages.append({"role": "user", "content": results})

    yield {"messages": ["No pude completar la búsqueda. Pregúntale a alguien del piso."],
           "cards": cards, "suggestions": [], "historial": sin_rechazo()}
