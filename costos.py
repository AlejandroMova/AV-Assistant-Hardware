"""Costo por conversación del chat del cliente — solo lo ve el superadmin (/superadmin/costos).

Cada llamada que cuesta (Claude, SerpAPI, Voyage) anota una fila en la lista del turno
(`TURNO`); server.procesar_turno la crea al empezar el turno y la guarda en `api_costos` al
terminar. Fuera de un turno del chat (subida de PDFs, cotizador, tests, notebook) no hay lista
y `anotar` no hace nada. Un ContextVar en vez de un callback más: las llamadas viven dentro
de tools y de db.buscar_fichas, y pasarles un callback cambiaba muchas firmas.

Los precios van a mano (USD). Si cambia el modelo o el plan de SerpAPI, se actualizan aquí.
"""
import logging
from contextvars import ContextVar

log = logging.getLogger("altavision.costos")

# $ por millón de tokens: (entrada, salida). Caché: escribir 1.25x (5 min) o 2x (1 h), leer 0.1x.
# ponytail: Haiku 5.5 cobra 5x arriba de 100k tokens de prompt ($0.50/$2.50); no se modela porque las
# llamadas del chat andan en ~22-40k. Haiku 4.5 sigue: respaldo de rechazos y MODELO_AGENTE.
CLAUDE = {"claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.00, 5.00), "claude-sonnet-5": (2.00, 10.00)}
WEB_SEARCH = 0.01    # por búsqueda ($10 / 1000)
SERPAPI = 0.015      # ponytail: plan Developer ($75 / 5000 búsquedas); cambiar si el plan es otro
VOYAGE = 0.06 / 1e6  # voyage-4, por token (precio de lista, aunque caiga en lo gratis)

TURNO: ContextVar[list | None] = ContextVar("costos_turno", default=None)


def anotar(proveedor, usd, **detalle):
    filas = TURNO.get()
    if filas is not None:
        filas.append({"proveedor": proveedor, "usd": usd, "detalle": detalle})


def claude(modelo, usage):
    """Anota una llamada a Claude a partir de su `usage` (tokens, caché y web_search)."""
    if modelo not in CLAUDE:
        log.warning("modelo sin precio en costos.py: %s — se cobra como Haiku", modelo)
    entrada, salida = CLAUDE.get(modelo, CLAUDE["claude-haiku-4-5"])
    n = lambda obj, campo: getattr(obj, campo, None) or 0  # noqa: E731 — los campos pueden venir en None
    escrito = n(usage, "cache_creation_input_tokens")
    desglose = getattr(usage, "cache_creation", None)
    w1h = n(desglose, "ephemeral_1h_input_tokens")
    w5m = n(desglose, "ephemeral_5m_input_tokens") if desglose else escrito  # sin desglose: todo a 5 min
    busquedas = n(getattr(usage, "server_tool_use", None), "web_search_requests")
    usd = (n(usage, "input_tokens") * entrada + n(usage, "output_tokens") * salida
           + n(usage, "cache_read_input_tokens") * entrada * 0.1
           + w5m * entrada * 1.25 + w1h * entrada * 2) / 1e6 + busquedas * WEB_SEARCH
    anotar("claude", usd, modelo=modelo, input=n(usage, "input_tokens"), output=n(usage, "output_tokens"),
           cache_read=n(usage, "cache_read_input_tokens"), cache_write=escrito, web_search=busquedas)
