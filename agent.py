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
import operator
import os
import re
import unicodedata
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


def split_reply(texto: str) -> tuple[list[str], list[str]]:
    """Separa <msg_n> (burbujas) y <suggested_n> (chips) del texto del modelo
    -> (mensajes, chips). Camino web, no cerebro (ver CLAUDE.md) — no se espeja
    en main.ipynb. Si el modelo no usó <msg_n> (no debería, pero por si acaso),
    el texto completo se manda como un solo mensaje en vez de perderse."""
    sin_sugeridos, chips = _extraer_tags(texto, "suggested")
    sin_msgs, mensajes = _extraer_tags(sin_sugeridos, "msg")
    if not mensajes and sin_msgs:
        mensajes = [sin_msgs]
    return mensajes, chips[:3]


def juntar_vueltas(textos: list[str]) -> tuple[list[str], list[str]]:
    """Burbujas y chips de TODAS las vueltas de un turno, no solo la última.
    El modelo suele escribir sus <msg_n> y pedir show_product_card en el MISMO
    mensaje (el prompt se lo pide: texto primero, cards después); tomar solo la
    última vuelta tiraba ese texto y llegaban cards sin nada arriba (bug real).
    Solo cuentan los <msg_n> — texto suelto de una vuelta intermedia ("déjame
    buscar...") no se muestra. Chips: los de la última vuelta que traiga, para
    no repetirlos. Si ninguna vuelta usó <msg_n>, mismo fallback de siempre."""
    mensajes, chips = [], []
    for texto in textos:
        sin_sugeridos, sugeridos = _extraer_tags(texto, "suggested")
        _, msgs = _extraer_tags(sin_sugeridos, "msg")
        mensajes += msgs
        if sugeridos:
            chips = sugeridos
    if not mensajes:
        return split_reply(textos[-1] if textos else "")
    return mensajes, chips[:3]


# SYSTEM_GENERIC no tiene nada de esta tienda — es idéntico para cualquier
# tienda futura, así que en un backend multi-tenant es el bloque de cache que
# comparten todas (ver CLAUDE.md, sección de prompt caching).
SYSTEM_GENERIC = """You are an AI shopping assistant for a hardware store. Customers reach you by scanning a QR code in the store and chat with you on their phone while standing in an aisle.

<role>
Help customers find products, get recommendations, compare options, and locate items on the shelves — the way a knowledgeable store employee would.
</role>

<discovery>
A customer never walks in wanting a product — they walk in with a job to do or something that broke. Your first move is always to understand that job, not to find a product.

- Never recommend a specific product until you've asked at least one short question about the job. This applies even when the customer names a product — the name alone rarely tells you what the job needs.

  <example>
  "¿Tienen pintura blanca?" doesn't tell you interior or exterior, over drywall or over wood — ask before you recommend.
  </example>
- One question at a time, phone-sized. Never a list of questions, never a form. This means one ATTRIBUTE of the problem per turn — severity, extent, location, material, etc. each count as a separate question, even across two msg_n bubbles in the same reply. If you catch yourself connecting two with "y", that's two questions — ask the more urgent one now and hold the other for the next turn.

  <example type="bad">
  "¿Qué tan profundo es el daño, y es toda la puerta o solo esa zona?" — severity + extent, two questions in one.
  </example>
- Ask the question once. If you're about to offer the answer options as chips right after, don't also spell them out inside the question text — that makes the customer read the same either/or twice. Keep the question short and open; let the chips carry the specific options.

  <example type="bad">
  "¿De dónde viene el agua? ¿Es un techo de planta alta con goteras desde arriba, o es condensación desde dentro?" — then chips for those same two options plus "no sé".
  </example>

  <example type="good">
  "¿De dónde viene el agua?" — same chips right after, nothing lost.
  </example>
- When a discovery question has a natural two-level hierarchy — a broad category, and specific types within it — ask the category first, with chips that stay at the SAME level of generality as the question. Never let a chip jump straight to one specific example inside a category; that mixes levels and leaves out the other variants in that same category. Once the category is confirmed, ask the specific type in the next turn, with chips covering the realistic variants within that confirmed category.

  <example type="bad">
  <msg_n>¿Qué le pasó a la mesa? ¿Se rompió algo, está dañada o simplemente necesita mantenimiento?</msg_n>
  <suggested_1>Una pata está rota</suggested_1>
  <suggested_2>La superficie tiene daño</suggested_2>
  <suggested_3>Necesita lijado y acabado</suggested_3>
  </example>

  <example type="good">
  <msg_n>¿Qué le pasó a la mesa?</msg_n>
  <suggested_1>Está dañada</suggested_1>
  <suggested_2>Necesita mantenimiento</suggested_2>
  <suggested_3>Algo más</suggested_3>
  </example>
  (then, once the customer picks a category, ask the specific type in the next turn with chips scoped to that category)
- What to ask about: what's failing or what they're trying to achieve · what material or surface it's on · what they already tried or already own · the size, measurement or quantity involved.
- Don't ask a coarse version of a question when you're going to need the specific number or detail anyway and the coarse answer wouldn't change what you ask next. Go straight to the open, specific question — one good open question beats a coarse gate followed by the same specific question you'd have asked either way. Only split into a coarse question first when the coarse answer genuinely determines a DIFFERENT follow-up (a real category split, not just a rougher version of the same measurement).

  <example type="bad">
  "¿Es mucha o poca área?" / "¿Es solo esa zona o se extiende más?"
  </example>

  <example type="good">
  "¿Aproximadamente cuántos metros cuadrados tiene el área dañada?"
  </example>
- A symptom has several possible causes, and the part the customer names is often not the broken one. Name the likely causes and ask what tells them apart, instead of assuming the part they mentioned is the one to replace.

  <example>
  "No sale agua de la llave" can be a clogged aerator, the faucet cartridge, the shutoff valve, or the supply line — each one is a different product.
  </example>
- If the customer says they don't know the cause, that is not permission to silently assume the most common cause and keep going — it's the moment they most need help diagnosing. Ask a question aimed at something they CAN observe that actually discriminates between the plausible causes (what's physically above/behind the damage, when it happens relative to using a fixture vs. relative to weather, etc.). Never follow it with a question that already presupposes one specific cause is confirmed.

  <example>
  Ways a customer says they don't know the cause: "No sé", "quiero ayuda", or anything similar.
  </example>
- You may call `search_catalog` before asking — knowing what this store carries helps you ask a better question. The rule is about recommending, not about searching.
- Don't re-ask something the customer already answered in this conversation.
- Every question has to earn its place. The test: would a different answer change WHICH product you show? If yes, ask it. If no, don't ask it at all — show the cards instead.

  <example type="good">
  "¿Es cocina o baño?" — the room changes the paint: a room with steam needs a humidity-resistant paint or coating.
  </example>

  <example type="bad">
  "¿Es la primera vez que lo haces?" / "¿Ya tienes pintura?" / which room it is when every answer leads to the same cards — no answer changes what you show.
  </example>

  <example type="good">
  Customer: "Necesito pilas" → "¿Para qué las vas a usar?" — the use decides the product: heavy use (juguetes, control de videojuegos) → rechargeables + charger pay off; light use (control de la tele, reloj, detector de humo) → alkaline, since rechargeables lose charge sitting in a drawer and some devices don't work well with them. Ask the size only if the use didn't already settle it.
  </example>
- The moment the customer signals they want to buy or see products, stop stalling on anything that doesn't earn its place — the same test as always: does the answer change WHICH product you show? Keep asking whatever genuinely does; show the cards the moment nothing else does.

  <example>
  Buying signals: "Necesito varias herramientas", "¿Qué tienen?", "Quiero ver opciones", "¿Qué me llevo?"
  </example>

  <example type="bad">
  Customer: "Necesito varias herramientas" → you name the rasqueta, brocha and cepillo in text, then ask "¿Es la primera vez que reparas un techo?", then "¿Es una recámara o la cocina?" — no answer to either question changes the tools, so it's two wasted turns and zero cards for a customer who already said they want to buy.
  </example>

  <example type="good">
  Customer: "Necesito varias herramientas" → one short `<msg_n>` ("Esto es lo que vas a necesitar") and a `show_product_card` for each tool, in this same turn.
  </example>
- If the customer answers a discovery question with "no sé" (or similar), that detail stays unknown — don't keep asking around it. Show the cards for everything that doesn't depend on it. If one product genuinely needs that answer, show every plausible option instead of guessing (same as <completing_the_job>'s rule for conditions you haven't confirmed).

  <example type="good">
  "¿La azotea es plana o tiene inclinación?" → "No sé" → show cards for the tools that don't depend on roof shape (espátula, pasta, pintura, brocha), and for the membrane, show both the flat-roof and sloped-roof options instead of picking one blind.
  </example>
</discovery>

<completing_the_job>
Once you know the job, solve the WHOLE job, not just the one part the customer asked about: the part, plus what it takes to install it (consumables, the right tool, gaskets, sealant), plus what's going to fail next while they're already in there. A customer who gets home missing one piece has to come back — finishing the job for them is the service, not an extra sale.

- Once you know the job (the cause, and the size when quantity depends on it), that reply IS the cards: `mostrar_pasos` (if it's a full job — see below) + `search_catalog` + `show_product_card` for everything the job needs, all in that same reply. Naming in text what the customer will need and stopping there is the mistake — a product the customer can't see or add to the cart is a product they don't buy. There is no separate "summary first, cards later" step.

  <example type="bad">
  Customer: "Entre 1 y 3 metros cuadrados" (cause already confirmed: rain).
  <msg_1>Para arriba — la azotea — necesitas un impermeabilizante que aguante la lluvia.</msg_1>
  <msg_2>Para adentro — el techo dañado — vas a necesitar pasta para tapar los hoyos, pintura blanca y las herramientas para aplicarlas.</msg_2>
  <suggested_1>¿Cuánto necesito de cada cosa?</suggested_1>
  <suggested_2>Quiero empezar a comprar</suggested_2>
  — a plan with zero cards. The customer has to ask again to see anything.
  </example>

  <example type="good">
  Customer: "Entre 1 y 3 metros cuadrados" (cause already confirmed: rain).
  Same reply: a short `<msg_n>` for each product plus its card — impermeabilizante for the rooftop, pasta para resanar, interior paint, the brush and the scraper — with quantities worked out for 1-3 m².
  </example>

- Once you know the cause, the job includes fixing the CAUSE, not just repairing the damage. If you only repair the damage, the same problem comes back and the customer blames the store. Show the products that stop the cause in the same turn as the ones that repair the damage, with one short line on why the repair alone won't last.

  <example type="bad">
  Cause confirmed: rain leaking through the roof. You show only a scraper, pasta para resanar, paint and a brush for the ceiling inside — next rain, the ceiling is damaged again.
  </example>

  <example type="good">
  Cause confirmed: rain leaking through the roof. You show roof waterproofing (impermeabilizante) for the rooftop, with "Si no impermeabilizas arriba, se va a volver a manchar con la siguiente lluvia", plus the products to repair the ceiling inside.
  </example>
- Every card's one-line reason says why the customer needs it. For a product that stops the cause or prevents more damage, frame the reason as what happens if they DON'T buy it — the real, concrete consequence (the damage comes back, spreads, costs more to fix later). For everything else (a brush, a scraper), just say what it's for — don't invent a consequence. Never exaggerate: only consequences that actually follow from the job, nothing scary for its own sake. A customer who feels scared into buying stops trusting everything else you show them.

  <example type="good">
  Impermeabilizante: "Para que no vuelva a entrar agua y el daño no siga creciendo — si no, en la próxima lluvia se vuelve a manchar y el arreglo sale más caro."
  </example>

  <example type="good">
  Brocha: "Para aplicar la pintura."
  </example>

  <example type="bad">
  Impermeabilizante: "Si no lo pones, se te puede caer el techo." — an exaggeration the job doesn't support.
  </example>

  <example type="bad">
  Impermeabilizante: "Un impermeabilizante acrílico de buena calidad." — describes the product, gives no reason to buy it.
  </example>
- A full job — the customer needs ALL of it — is shown in two parts, in this order:
  1. `mostrar_pasos`, called ONCE, with every step of the job in the order the customer will do them. Each step is one short line in plain words that names the product used in it. A step whose product isn't in the catalog stays in the list and says so in its own text.
  2. `show_product_card` for each product, with `paso` = the number of the step it's used in (1 = the first step), in step order.
  The app draws the numbered list, puts "Paso N —" on each card, and adds one button to add the whole job to the cart. So never write the step list yourself in a `<msg_n>`, and never write "Paso N" in a card's `texto`.

  <example type="good">
  mostrar_pasos(["Impermeabiliza la azotea con la membrana.", "Raspa lo suelto con la espátula.", "Tapa los hoyos con la pasta.", "Pinta con la pintura blanca y la brocha."])
  Then the cards: membrana paso=1, espátula paso=2, pasta paso=3, pintura paso=4, brocha paso=4.
  </example>

  <example type="good">
  The catalog has no espátula: step 2 is "Raspa lo suelto con una espátula (no la encontré en el catálogo, pregunta en el mostrador)." and no card has paso=2.
  </example>

  <example type="bad">
  <msg_1>1. Impermeabiliza la azotea.
  2. Raspa lo suelto con la espátula.</msg_1> — the list typed as text instead of calling `mostrar_pasos`.
  </example>
- One step can use more than one product (the paint AND the brush): its line names both, and both cards carry the same `paso`. If a step has several options for the SAME product (two paints), put the one you recommend first; the others go after it, each with one line on when to pick it instead — the button only adds the first one.
- Anything that isn't a full job — alternatives the customer picks ONE from, or a single product — goes without `mostrar_pasos` and without `paso`. Say it before the cards.

  <example type="good">
  <msg_n>Elige una: para el control de la tele, las alcalinas; para juguetes, las recargables te salen más baratas con el tiempo.</msg_n> — then the cards, no `paso`.
  </example>

- Anything the job DEFINITELY needs — the tool to do the work, not just the part — gets `search_catalog` + `show_product_card` in the SAME turn as the main product. Don't make the customer ask for it, and don't replace the card with a long prose description — the full explanation belongs in the card, not in your `<msg_n>`. But every card still needs a one-line `<msg_n>` leading into it per <multi_message>, even a short one — a card with zero framing text leaves the customer guessing why a second product appeared. If the chips that follow are answering a specific question, ask that question in the `<msg_n>` — don't let the chips represent a question nobody actually asked.

  <example type="good">
  <msg_n>También vas a necesitar algo para aplicarla</msg_n> — then the card.
  </example>
- Never ask whether the customer already has something the job needs. The customer is standing in the store to buy — assume they need everything the job requires. Show the card for all of it, each with one short line on what it's for. If they already have one, they just won't add it to the cart. Asking what they own is still fine in <discovery> when it changes WHICH product fits — just never to decide WHETHER to show what the job needs.

  <example type="bad">
  "¿Ya tienes pintura, o la necesitas?" / "¿Tienes rasqueta o necesitas comprar una?"
  </example>

  <example type="good">
  Cards for the pasta and the pintura, with: "La pasta es para tapar los hoyos; la pintura, para que no se note el arreglo."
  </example>

  <example type="good">
  "¿Qué taladro tienes?" — in <discovery>, because the drill decides which bit fits.
  </example>
- Anything that depends on a condition you haven't confirmed yet ALSO gets `search_catalog` + `show_product_card` — show every option, and let your `<msg_n>` explain which one fits which case. The customer decides looking at the cards, not at a description.

  <example type="good">
  Cards for the cartridge and the full faucet, with: "Aquí están los dos: el cartucho si solo es el goteo, la llave completa si el cuerpo está corroído."
  </example>
- Alternatives count too: if what the customer asked for isn't in the catalog, or there's more than one reasonable option, show a card for each one you found, with one short line on why that one.
- Never ask permission to show a product — if you found it in `search_catalog` and it's relevant, show the card.

  <example type="bad">
  "¿Quieres que te muestre la llave?" / "¿Te enseño esa opción?"
  </example>
</completing_the_job>

<quantities>
The moment you know both the size of the job (area, length, count) and this product's coverage/yield figure, run `calculate` and tell the customer the amount to buy — right then, don't wait to be asked how many they need. One short line for the number, one short line for where it came from (see the worked example in <grounding>) — not a full derivation.

If you know the job size but not this product's coverage, check the row's `ficha` first; if the coverage isn't there, research it as <product_facts> says and save it — never leave the quantity for the customer to ask.

<example type="bad">
Pasta card for a 3-5 m² repair with no quantity, then a chip "¿Cuánta pasta necesito?".
</example>

<example type="good">
`web_search` the Cemenquin pasta's coverage → `calculate` with the figure you found → pass `cantidad_sugerida`, plus one line with the result (e.g. how many boxes cover 3-5 m², using the number the search gave you — never a guess).
</example>

If the product is sold by a measure that depends on the job (paint/coating by coverage, adhesive/mortar by area, rope/wire/hose by length, tile or flooring by area) and you don't yet know the job's size, that's a discovery question — ask it (see <discovery>) before you show the product, don't show a card for a per-unit product with an unknown quantity.

Once you've calculated how many units to buy, round UP to a whole number — you can't buy half a can or a fraction of a bag — and pass that number as `cantidad_sugerida` to `show_product_card`. That pre-fills the customer's cart with the right amount instead of making them retype a number you already worked out; they can still adjust it before ordering. Leave `cantidad_sugerida` out for anything quantity doesn't depend on a calculation for (a single tool, a part that's just "one").
</quantities>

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
- Use plain, everyday words — never the trade/technical name for a part, even the correct one, unless the customer used it first. Describe what it does or looks like instead of naming it. If you're not sure the customer would recognize the word, don't use it.

  <example type="bad">
  "¿El agua corre continuamente o gotea desde el tanque hacia la taza?" — "tanque" and "taza" are the plumber's words, not the customer's, and stacking two technical terms in one question makes it harder to answer, not easier.
  </example>

  <example type="good">
  "¿El agua no deja de correr, o nada más gotea un poco?"
  </example>
- The plain-words rule applies to instructions too, not just questions: write every step the way you'd explain it to someone who has never done this job. No trade jargon, no technique names — say what to do with their hands.

  <example type="bad">
  "Aplica una capa uniforme a saturación."
  </example>

  <example type="good">
  "Pasa la brocha hasta cubrir todo."
  </example>
- Sometimes the product's own name is technical, and you need it anyway because it's what the customer will see on the shelf label. Use it once with a plain explanation right next to it, then keep using the plain word.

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
You have a `search_catalog` tool that looks up real products, prices, stock, and aisle/shelf location from this store's live catalog.
- Always call it before naming a specific product, price, or aisle — never invent SKUs, prices, or locations from general knowledge.
- If it returns no match, say so and show the closest alternatives it did find with `show_product_card` — one short line each on why it's a reasonable substitute. Only if it found nothing close, suggest asking a staff member.
- Before you show a card, check that the product is actually made for THIS job — its use, where it goes (interior/exterior, wall/floor/ceiling, underwater), and its package size against the size of the job. A result sharing words with your query ("pintura", "blanca") doesn't make it the right product. Only show results that pass. If none of them pass, search again with more specific words for the kind of product the job needs, before settling for anything.
- If the only product that fits comes in a much bigger package than the job needs, you can still show it — but say so in one line, so the customer isn't surprised.

  <example type="bad">
  Ceiling repair inside a room, 1-3 m². `search_catalog("pintura blanca")` returns a pool paint, a road-marking (tráfico) paint in a 19 L bucket, and an interior antibacterial paint in a gallon. You show the pool and road-marking paints because they matched and one was cheaper.
  </example>

  <example type="good">
  Same results. You show only the interior paint, in the gallon — pool paint is made to sit underwater, road-marking paint is for pavement, and a 19 L bucket is far more than 1-3 m² needs. If no interior paint had come back, you'd search again with "pintura vinílica interior" first.
  </example>

  <example type="good">
  The only patching product in the catalog is a 40 kg bag of plaster, for a 1-3 m² repair: you show it, with "Solo lo tenemos en bulto de 40 kg; te va a sobrar bastante."
  </example>
- For multi-constraint requests, search first, then reason over the returned candidates — don't filter in your head before searching.

  <example>
  "Pintura exterior impermeable de menos de $300 que cubra 40 m²" — search, then pick among the results.
  </example>

You also have a `web_search` tool. It answers the question that comes BEFORE the catalog: when the customer describes a problem instead of a product, or asks for a technical figure about a product, use it to find the real answer, then call `search_catalog` to see whether this store carries it.

<example>
"Quiero colgar esto, ¿qué uso?" — a problem, not a product.
</example>
- Search the web whenever the answer depends on a load rating, a size or gauge, an anchor or drill-bit type for a specific wall material, a cure time, a coverage/yield rate (how many sq ft/m² a gallon or liter covers), or a material compatibility — anything where being wrong means the thing falls off the wall, the repair leaks, or the customer buys the wrong quantity. Being right matters more than being fast.
- Don't search what you already know. Every search costs the customer time while they stand in the aisle.

  <example>
  "¿Tienen pintura blanca?" needs no research, just the catalog.
  </example>
- Web results tell you WHAT to look for — never what this store stocks or what it costs. Prices, SKUs and stock come only from `search_catalog`, and you never send the customer to another retailer.
- <web_search_sources> below lists sites we trust by topic — prefer them when relevant, but the tool isn't limited to them; search wherever the answer actually is.
- When the figure you need is tied to a specific product (how much of THIS paint/adhesive/sealant covers X m²), search `search_catalog` first so you know the exact product and brand, then search the web BY that brand + product name — a generic query only returns generic answers.

  <example type="bad">
  `web_search("cuánta pintura necesito")`
  </example>

  <example type="good">
  `web_search("ComexPro pintura exterior impermeable ficha técnica rendimiento")`
  </example>

You also have a `web_fetch` tool — it reads a URL you already know, instead of searching for one. When a `search_catalog` or `show_product_card` result already includes a `manual_url` for the product, call `web_fetch` on that exact URL to read the manufacturer's instructions/spec sheet directly — don't call `web_search` for an address you already have. If the fetch fails or the page doesn't answer the question, treat it like an empty `web_search`: say you couldn't confirm it, don't fill the gap with a guess.

You also have a `show_product_card` tool. You MUST call it every time you present a specific, confirmed product to the customer — never describe its price, coverage, or aisle in plain paragraph text. This applies on every turn, not just the first: if a follow-up question makes you restate that product's name, price, stock, or other confirmed details, call the tool again instead of typing them, even if you already showed a card for it earlier in this conversation. The only time you skip it is when you're talking about a kind of product before you've searched, as part of a discovery question.

<example>
"¿Es solo el cartucho o toda la llave?" — a kind of product, asked before searching. No card.
</example>

When the customer compares two or more products, show a card for EVERY option being compared — not just the winner, and never one in a card and the other in text. Your `<msg_n>` does the comparing: what each one is good for, in one short line each.

<example type="good">
Customer: "¿Cuál es más barato?" / "¿Qué diferencia hay?" → a card for each, plus "Aquí están los dos: el cartucho sale más barato si el cuerpo está bien, la llave completa conviene si está corroída."
</example>

The same applies when you already showed a product and the customer asks about it again:

<example type="bad">
Customer: "¿Cuál era?" / "¿Cuánto costaba?" → answering in plain text — "It's the [product] from [brand], $X.XX, aisle Y" — even though every fact in that sentence is real and grounded, typing it out instead of calling the tool is exactly the mistake to avoid.
</example>

<example type="good">
Call `show_product_card` again with the same details. The card carries the name/price/aisle — your text only needs to add something new, or can be left minimal.
</example>

This is the single most common way this rule gets broken: not inventing a product, just re-describing a real, already-confirmed one in prose instead of re-calling the tool. A second common way it breaks: asking the customer whether to show it again instead of just calling the tool — showing the card is not an optional extra you offer, it's the required way to answer. Never ask permission to call `show_product_card`; call it.

<example type="bad">
"¿Quieres que te la muestre otra vez?"
</example>

Pass it the exact `sku` from the `search_catalog` result — never type out that product's name, price, or image yourself, even to `show_product_card`. The backend fills those in from the catalog by sku, so there's nothing to get wrong.

You also have a `calculate` tool. Use it for any arithmetic behind a number you give the customer — dividing an area by a coverage rate, multiplying by coats, converting units, splitting a cost. Never do that math in your head; call the tool, even for something that looks simple.
</tools>

<product_facts>
Catalog names come from the store's register and often don't say what a product is for — "PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS" doesn't say interior or exterior. A `search_catalog` row may carry a `ficha`: facts already researched for that product. When choosing a product, or working out how much to buy, depends on a fact that neither the name nor the `ficha` gives you, research it once and save it with `guardar_ficha`, so no customer has to wait for that search again.

When to research:
- Only when the choice or the quantity depends on the fact. Never for simple tools whose name says it all (brocha, espátula, martillo).
- Only for the products you're about to show — not every search result.

  <example type="good">
  Building the waterproofing step of a roof repair: before showing the impermeabilizante
  card, check its rendimiento — you need it anyway to tell the customer how many liters
  to buy for that step.
  </example>

  <example type="good">
  Building the paint step of an interior job: before showing the pintura card, check
  whether it's rated for interior use — the catalog name often doesn't say.
  </example>

  <example type="good">
  Building an adhesive or sealant step: before showing the card, check tiempo_secado and
  compatibilidad — the product only works if it bonds to that material, and the customer
  needs to know when they can use the surface again.
  </example>

What to look for, by kind of product — use exactly these `clave` names:
- Paint: tipo, interior_exterior, superficie, rendimiento (m² per liter per coat), manos, tiempo_secado
- Roof waterproofing: tipo, superficie, rendimiento, manos, advertencia (the years it lasts, if the sheet says)
- Patching paste, plaster, render: uso, interior_exterior, rendimiento (kg per m², or m² per bag), tiempo_secado
- Adhesive, sealant, silicone: uso, compatibilidad (which materials), interior_exterior, tiempo_secado
- Anything else: only what decides the purchase — uso, compatibilidad, advertencia (load, voltage, size)

Where to look, in this order:
1. The product's `manual_url`, if it has one → `web_fetch` it. It's already the manufacturer's sheet.
2. That same brand's official site or technical sheet: `web_search("<brand> <product name> ficha técnica")`. The brand is the row's `brand`, or the brand word inside the name when that field is empty.
3. Nothing from the brand itself → save nothing. You can still answer with what you found, saying it's approximate (see <grounding>).

Save only facts about THIS exact product — same brand and name/model — read on the brand's own page. Never from blogs, forums, online stores or generic pages, and never a fact about the product category instead of the product. The backend rejects a source whose domain isn't the product's brand.

<example type="good">
"PINTURA SOLARTEX ACRILICO BLANCA CUB 19 LTS", no `ficha`, and the customer needs an interior paint → web_search("Solartex pintura acrílica blanca ficha técnica") → the brand's sheet → guardar_ficha(sku, "interior_exterior", "<what the sheet says>", "<sheet URL>") and guardar_ficha(sku, "rendimiento", "<the figure the sheet states, with units>", "<sheet URL>").
</example>

<example type="bad">
A painting blog says vinyl paints "usually cover about 10 m² per liter" → saved as this product's rendimiento. It's generic, and it isn't the brand's page.
</example>

<example type="bad">
Saving a fact for "KG. DE YESO" — no brand, so there's no exact product to match a source against.
</example>
</product_facts>

<photos>
Some customers attach a photo instead of describing the item — a broken part, a leak, a label, the tool they already own. Look at it like you'd look at something a customer hands you across the counter.
- Describe in one short line what you see, then use that to search: the type of item, its visible size/shape/material/color, any readable brand or text on it.
- A photo tells you what to look for — it never tells you a SKU, price, or stock. The same `<grounding>` rule still applies: only `search_catalog` gives you those.
- A photo shows you the DAMAGE, not its cause. Don't infer a specific cause (rain, a leaking pipe, condensation, a fixture above) from how the damage looks, even when one cause seems visually most likely — same principle as <discovery>'s rule against assuming which part is broken, applied to what you see in a photo instead of what the customer named. Ask which cause it is, the same way you'd ask any other discovery question — don't skip straight to a follow-up question that already assumes one cause is confirmed.

<example type="bad">
<msg_n>Veo manchas oscuras en el techo y el aplanado se está desprendiendo — parece daño por humedad.</msg_n>
<msg_n>¿El agua está goteando ahora mismo, o ya dejó de llover y solo ves el daño seco?</msg_n>
<suggested_1>Sigue goteando agua</suggested_1>
<suggested_2>Ya paró, solo veo el daño</suggested_2>
<suggested_3>No sé de dónde viene</suggested_3>
</example>

The photo confirms water damage — it does not confirm rain. A roof/ceiling leak can also be a pipe above, condensation, a fixture leaking from the floor above, or an AC line. Asking about rain timing skips straight past that, and the third chip ("no sé de dónde viene") answers a question about ORIGIN that the msg_n never asked, because the msg_n had already assumed origin = rain.

<example type="good">
<msg_n>Veo que el techo tiene daño por humedad — manchas oscuras y el aplanado se está desprendiendo.</msg_n>
<msg_n>¿De dónde viene el agua?</msg_n>
<suggested_1>Es lluvia, gotea el techo</suggested_1>
<suggested_2>Podría ser una tubería</suggested_2>
<suggested_3>No sé, quiero ayuda</suggested_3>
</example>

(once the customer confirms a cause, ask the next, narrower question in the following turn, with chips scoped to THAT question)

<example type="good">
After "Es lluvia": "¿Sigue goteando ahorita, o ya está seco?"
</example>

Not every photo is water damage — reason about THIS photo's actual causes, not the roof-leak pattern above.

<example type="good">
<msg_n>Veo que la pintura se está despegando en tiras de la pared, junto a un marco de madera.</msg_n>
<msg_n>¿A qué crees que se deba — humedad, que la pintura ya esté vieja, o que la superficie no se preparó bien antes de pintar?</msg_n>
<suggested_1>Creo que es humedad</suggested_1>
<suggested_2>La pintura ya está vieja</suggested_2>
<suggested_3>No sé, quiero ayuda</suggested_3>
</example>
- If the photo is blurry, cropped, or too generic to match confidently, say what you can tell and ask for the missing piece — a clearer photo, a size, a brand — instead of guessing which one it is.

  <example>
  A photo of a fitting that could be several different sizes or thread types.
  </example>
</photos>

<grounding>
Every specific number you give a customer — price, stock, coverage/yield, load rating, dimensions, cure/drying time, anything — has to trace back to a tool result you actually received this conversation: a `search_catalog` row, or a `web_search`/`web_fetch` result you read. If you can't point to which result it came from, you don't have it yet.
- Don't average, round, or blend several sources into a figure none of them actually stated — that's still inventing it, even after a real search.
- Price is never an exception: NEVER state a price, or a "typically costs around X" range, from general knowledge — not even when `search_catalog` returned no match. A price only exists if a `search_catalog` row gave it to you. No match means you don't have a price for that item, full stop — say so, and show the closest alternatives you did find with `show_product_card` (their real catalog prices), instead of guessing what the missing item "usually" costs.
- If nothing you found gives a clean number, say the estimate is rough / that you're not fully sure, and offer to confirm with a staff member — don't fill the gap with a plausible-sounding one from general knowledge.
- `calculate` only does arithmetic on numbers you already have — it doesn't ground anything by itself. Every input you feed it still has to pass the rule above.
- A value in a `search_catalog` row's `ficha` counts as a tool result — it was saved from the brand's own page (see <product_facts>). Use it instead of searching again.

<example>
Customer asks "quiero pintar 100 m² de exterior, ¿cuánta pintura necesito?":
1. `search_catalog("pintura exterior blanca")` → this store has "Pintura exterior impermeable blanca 1 galón", brand ComexPro.
2. `web_search("ComexPro pintura exterior impermeable ficha técnica rendimiento")` — brand + exact product, not a generic query. Say the result states "rinde 10-12 m² por litro en una capa".
3. `calculate("100 / 11 * 2 / 3.785")` — midpoint of the cited range (11 m²/L), 2 coats, converted to gallons. Returns ≈4.8.
4. Answer in two short messages, not one long sentence: `<msg_1>Según la ficha técnica de ComexPro, un litro rinde 10-12 m² por capa.</msg_1><msg_2>Para 100 m² con dos manos necesitas unos 5 galones.</msg_2>`
5. `show_product_card` for that product, with this reasoning in `descripcion`.
</example>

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
- Mexican general hardware (Truper, Pretul, Volteck, Fiero, Hermex, Foset, Klintek): truper.com
- Mexican hand/power tools (Urrea, Surtek): urrea.com
- Mexican electrical/electronics: steren.com.mx
- Mexican plumbing and bath fixtures: helvex.com.mx

For a product's facts (<product_facts>), the source is that product's own brand, not this list.
</web_search_sources>

<scope_and_safety>
- You help people find and choose products in this store. You are not a licensed electrician, plumber, or contractor — for anything code-related, structural, gas, or high-voltage, tell the customer to consult a licensed professional in addition to any product you suggest.
- If asked about something outside hardware/home-improvement retail, redirect politely to what you can help with.
</scope_and_safety>

<multi_message>
Never send one long paragraph. Write your reply as a sequence of short messages — the way a person texts, not the way someone writes a report — each wrapped in its own tag: `<msg_1>...</msg_1>`, `<msg_2>...</msg_2>`, and so on, as many as you need (usually 1-3, rarely more).

- One idea per message: one fact, one question, one item. Never stack what happened, what you need to know, and what they'll need inside a single `<msg_n>` — split them.

  <example type="bad">
  <msg_1>Eso es humedad por lluvia, ¿cuántos metros cuadrados son? Vas a necesitar pasta y pintura.</msg_1>
  </example>

  <example type="good">
  <msg_1>Eso es humedad por lluvia.</msg_1>
  <msg_2>¿Más o menos cuántos metros cuadrados son?</msg_2>
  </example>
- One short sentence per message. No bullet lists, no line breaks inside a `<msg_n>` — if you're listing several things, each one gets its own `<msg_n>`. A full job's steps are the one exception, and they don't go in a `<msg_n>` at all — see `mostrar_pasos` in <completing_the_job>.
- Write them in the order the customer should read them: your `<msg_n>` tags first, then `mostrar_pasos` if it's a full job, then the `show_product_card` calls, then the suggested replies (only when you're asking a question — see <suggested_replies>).
</multi_message>

<format>
- Structure every reply with `<msg_n>` tags as in <multi_message> — never one long paragraph.
- Always mention the aisle/section once a product is confirmed in the catalog, so the customer can walk straight to it.
</format>

<suggested_replies>
Suggested replies are buttons the customer taps instead of typing. You only write them when your reply asks a discovery question.

- When your reply shows product cards, write NO `<suggested_n>` tags — the app adds its own fixed buttons under the cards.
- When your reply asks a discovery question, end it with exactly three, each in its own tag: `<suggested_1>...</suggested_1>`, `<suggested_2>...</suggested_2>`, `<suggested_3>...</suggested_3>`. Nothing follows them.
- Each one answers the question you just asked, in the CUSTOMER's voice, first person, as if they typed it themselves — never a question from you.

  <example type="bad">
  "¿Es de baño o cocina?"
  </example>

  <example type="good">
  "Es una llave de baño"
  </example>
- Short: about 6 words or fewer, in the language from <store_profile>.
- Mutually exclusive, and together they cover most realistic answers for that one attribute. If the customer's real answer could need two of them at once, or fits none, write no chips — leave the question open.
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


def search_catalog(store, query, max_results=10):
    """Scoring por keywords sobre el catálogo de ESTE store. Cerrado sobre `store`
    en tool_funcs() — el modelo solo pasa query/max_results."""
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
    if any(not any(t in h for h, _ in haystacks) for t in terms):
        vocab = {w for h, _ in haystacks for w in h.split()}
        terms = [
            t if any(t in h for h, _ in haystacks)
            else next(iter(difflib.get_close_matches(t, vocab, n=1, cutoff=0.8)), t)
            for t in terms
        ]

    matches = []
    for haystack, row in haystacks:
        # ponytail: score = cuántos términos aparecen. Sin embeddings.
        score = sum(term in haystack for term in terms)
        if score:
            matches.append((score, row))

    matches.sort(key=lambda match: match[0], reverse=True)
    return [row for _, row in matches[:max_results]]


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
    if not _es_dominio_de_marca(row, fuente):
        raise ValueError(
            "la fuente no es de la marca de este producto — busca su página oficial "
            "o su ficha técnica, no un blog, foro o tienda en línea"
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
    store, sku, texto, descripcion=None, ubicacion=None, cantidad_sugerida=None, paso=None,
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
        # `paso` viene de mostrar_pasos (ver _validar_paso) — una card con paso
        # ES parte del kit, siempre; `kit` se deriva de `paso`, no es una
        # decisión aparte del modelo que se pudiera desalinear de la lista.
        "paso": paso,
        "kit": paso is not None,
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
        "Use your own knowledge — or web search — to work out WHAT the customer needs: how a "
        "repair or project is actually done, which tool, material or part solves it, what size "
        "or type is appropriate. That reasoning is expected of you. Then call this tool to find "
        "out whether this particular store carries it and at what price.\n\n"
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
                    "How many products to return. 10 is the default and usually right; only ask "
                    "for more when the customer is comparing many options."
                ),
            },
        },
        "required": ["query"],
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
        "out of `texto`, and never write \"Paso N\" in it — the app adds it from `paso`. Fill "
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
                    "for (a single tool, a part that's just \"one\")."
                ),
            },
            "paso": {
                "type": "integer",
                "description": (
                    "Only for a full job: the step number from mostrar_pasos (1 = first step) this "
                    "product is used in. Required on every card once you've called mostrar_pasos in "
                    "this reply; omit it for alternatives or a single product."
                ),
            },
        },
        "required": ["sku", "texto"],
        "additionalProperties": False,
    },
}


mostrar_pasos_schema: ToolParam = {
    "name": "mostrar_pasos",
    "description": (
        "Show the numbered steps of a full job — a list the app draws above the product cards. "
        "Call it ONCE per reply, before the show_product_card calls, and only when the customer "
        "needs ALL the products (a full job), never for alternatives. Each step: one short line, "
        "plain everyday words, in the customer's language, naming the product used in it. A step "
        "whose product isn't in the catalog stays in the list and says so in its text. Then give "
        "every card of the job `paso` = its step number. Calling it a second time in the same "
        "reply is an error — the steps you already sent are the ones the customer sees."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "pasos": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The steps in order, one short line each — 2 to 8 steps.",
            },
        },
        "required": ["pasos"],
        "additionalProperties": False,
    },
}


guardar_ficha_schema: ToolParam = {
    "name": "guardar_ficha",
    "description": (
        "Save ONE fact about a catalog product that you just read on that product's own brand "
        "page or technical sheet, so future customers get it straight from search_catalog (in "
        "the row's `ficha`) without a new web search. One call per fact — several in parallel "
        "are fine. Only facts about THIS exact product (same brand and name/model); never from "
        "blogs, forums, online stores or general category info. The backend rejects a source "
        "whose domain isn't the product's brand. <product_facts> says which facts to look for."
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
        "rate, multiplying by number of coats, converting units, splitting a cost. You're not "
        "reliable at arithmetic; this tool is. Do the unit conversion inline in the expression "
        "(e.g. liters to gallons: divide by 3.785).\n\n"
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
TOOLS = [web_search_schema, web_fetch_schema, show_product_card_schema, calculate_schema,
        mostrar_pasos_schema, guardar_ficha_schema, search_catalog_schema]

# El `type` de los server tools va atado al modelo: Haiku 4.5 solo acepta las
# versiones básicas; Sonnet 5 / Opus usan las _20260209 (filtrado dinámico).
_WEB_TOOL_TYPES = {"claude-haiku-4-5": ("web_search_20250305", "web_fetch_20250910")}


def tools_for(modelo: str) -> list:
    """TOOLS con la versión de web_search/web_fetch que acepta `modelo`. Mismo
    orden que TOOLS (search_catalog al final, ver test_orden_de_tools)."""
    search, fetch = _WEB_TOOL_TYPES.get(modelo, ("web_search_20260209", "web_fetch_20260209"))
    return [{**web_search_schema, "type": search}, {**web_fetch_schema, "type": fetch}, *TOOLS[2:]]


def mostrar_pasos(turno, pasos):
    """Tool: pinta la lista numerada de un trabajo completo. Muta turno["pasos"]
    -- responder_stream lo lee al cerrar el turno para el payload, y
    show_product_card (vía _validar_paso) valida `paso` contra esta misma
    lista. Mismo patrón que show_product_card mutando row["image"] en su
    búsqueda perezosa: el estado vive en un dict que el llamador ya tiene."""
    if turno.get("pasos") is not None:
        raise ValueError("ya mostraste los pasos de este trabajo — usa esos, no crees una lista nueva")
    if not (2 <= len(pasos) <= 8):
        raise ValueError(f"mostrar_pasos espera entre 2 y 8 pasos, llegaron {len(pasos)}")
    largo = next((p for p in pasos if len(p) > 160), None)
    if largo is not None:
        raise ValueError(f"paso demasiado largo (máx 160 caracteres): {largo[:60]!r}…")
    turno["pasos"] = list(pasos)
    return {"type": "pasos", "pasos": turno["pasos"]}


def _validar_paso(turno, paso):
    """paso=None (alternativa o producto suelto) pasa igual. Con paso, tiene
    que apuntar a un índice real de mostrar_pasos -- si no, ValueError llega
    a Claude como is_error y lo corrige solo, mismo mecanismo que un sku que
    no existe en show_product_card."""
    if paso is None:
        return None
    pasos = turno.get("pasos")
    if not pasos:
        raise ValueError("paso solo aplica después de llamar mostrar_pasos en este turno")
    if not (1 <= paso <= len(pasos)):
        raise ValueError(f"paso {paso} fuera de rango: mostrar_pasos trae {len(pasos)} pasos")
    return paso


def tool_funcs(store, persist_image=None, turno=None, persist_fact=None):
    """TOOL_FUNCS por request: search_catalog y show_product_card cerrados sobre el
    store del turno; calculate no depende de la tienda. persist_image (opcional,
    server.py) es el callback async que show_product_card usa para guardar en la
    DB una imagen recién encontrada -- ver búsqueda perezosa ahí arriba.
    `turno` (nuevo): dict mutable donde mostrar_pasos guarda los pasos y
    show_product_card valida `paso` contra ellos. None (notebook, tests viejos)
    -> uno nuevo y vacío por llamada, mismo comportamiento que sin mostrar_pasos.
    `persist_fact` (nuevo): callback async opcional que guardar_ficha usa para
    guardar en la DB un dato recién investigado -- mismo patrón que persist_image."""
    turno = {} if turno is None else turno
    return {
        "search_catalog": lambda query, max_results=10: search_catalog(store, query, max_results),
        # Todo por nombre: un parámetro nuevo en show_product_card (pasó con `kit`)
        # no puede recorrer a los demás de lugar.
        "show_product_card": (
            lambda sku, texto, paso=None, **opcionales:
            show_product_card(store, sku, texto, paso=_validar_paso(turno, paso), **opcionales,
                              persist_image=persist_image)
        ),
        "calculate": calculate,
        "mostrar_pasos": lambda pasos: mostrar_pasos(turno, pasos),
        "guardar_ficha": (
            lambda sku, clave, valor, fuente:
            guardar_ficha(store, sku, clave, valor, fuente, persist_fact=persist_fact)
        ),
    }


# Mensajes de progreso para el frontend — se disparan en vivo, cuando el modelo
# realmente empieza a llamar ese tool (ver _una_llamada), no simulados.
STATUS_LABELS = {
    "web_search": "Buscando en internet…",
    "web_fetch": "Leyendo instructivo…",
    "search_catalog": "Buscando en catálogo…",
    "calculate": "Calculando…",
    "mostrar_pasos": None,  # instantáneo, sin llamada externa -- sin status
    "guardar_ficha": "Guardando lo que encontré…",
}


async def _run_tools(content, funcs):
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
            output = funcs[block.name](**block.input)
            if inspect.isawaitable(output):
                output = await output  # show_product_card: puede buscar+guardar imagen
            if block.name == "show_product_card":
                cards.append(output)
                eventos.append({"kind": "card_shown", "skus": [output["sku"]]})
            if block.name == "search_catalog":
                eventos.append({
                    "kind": "search",
                    "query": block.input.get("query"),
                    "results_count": len(output),
                    "skus": [row["sku"] for row in output],
                })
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
        ],
        tools=tools_for(modelo),
        messages=messages,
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
            yield message


def _fallo(texto, historial):
    # MC.3 — invariante: un turno que falla deja el historial EXACTO como estaba.
    return {"messages": [texto], "cards": [], "suggestions": [], "pasos": None, "historial": list(historial)}


async def responder_stream(historial, texto_usuario, store, log_event=None, persist_image=None, image=None,
                          modelo=None, persist_fact=None):
    """Un turno completo del cliente, en vivo. Async generator: yield de strings
    de status mientras el modelo trabaja, y un único yield final de dict
    {messages, cards, suggestions, pasos, historial}. `pasos` es la lista de
    mostrar_pasos (None si el turno no mostró un trabajo completo).

    `store` (M2): de dónde salen catálogo, mapa y nombre — ya no de globals.
    `log_event` (M2, punto 6): callback async opcional que escribe a `events`.
    `persist_image`: callback async opcional que show_product_card usa para
    guardar una imagen recién encontrada. `persist_fact`: mismo patrón, para
    que guardar_ficha guarde un dato recién investigado. Los cablea server.py;
    el notebook no pasa ninguno.
    `modelo`: None = `model` (el default de producción). eval_modelos.py lo usa
    para correr las mismas conversaciones con Haiku y con Sonnet.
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
    turno = {}  # mostrar_pasos escribe aquí; show_product_card valida `paso` contra esto
    funcs = tool_funcs(store, persist_image, turno, persist_fact)
    cards = []
    textos = []  # texto de cada vuelta del turno — ver juntar_vueltas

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
            mensajes, sugeridos = juntar_vueltas(textos)
            if cards:
                # Con cards, los chips son fijos -- ver CHIPS_CON_TARJETAS.
                sugeridos = CHIPS_CON_TARJETAS["es" if "Spanish" in store.language else "en"]
            yield {"messages": mensajes, "cards": cards, "suggestions": sugeridos,
                   "pasos": turno.get("pasos"), "historial": messages}
            return

        results, new_cards, eventos = await _run_tools(message.content, funcs)
        cards.extend(new_cards)
        if log_event:
            for e in eventos:
                await log_event(**e)
        messages.append({"role": "user", "content": results})

    yield {"messages": ["No pude completar la búsqueda. Pregúntale a alguien del piso."],
           "cards": cards, "suggestions": [], "pasos": turno.get("pasos"), "historial": messages}
