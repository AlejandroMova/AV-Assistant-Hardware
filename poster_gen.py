"""Cartel de pasillo automático, a partir de la marca del tenant (logo + color,
M5) y el QR de cada tienda (M4) — cierra el hand-off manual a "Claude Design"
que M4 dejó a propósito (ver docstring de assets_routes.py) para el cartel
default; ese flujo manual se queda intacto para tamaños/idiomas especiales.

Reusa tal cual dashboard/public/posters-qr/poster_plantilla.html (la
plantilla de tokens) y el mismo enfoque de generar_posters.py (Playwright
headless sobre HTML con imágenes embebidas en base64) — ese script y su
tiendas.json se quedan donde están, solo para iterar el diseño en local;
este módulo los alimenta con datos reales de la DB en vez de JSON a mano.

Se dispara en BACKGROUND desde branding_routes (update_branding / upload_logo)
cada vez que cambia logo o color — nunca inline, para no bloquear el guardado
con el arranque de Chromium (~1-2s).
"""
import base64
import io
import os
from datetime import date
from pathlib import Path

import httpx
import qrcode
from playwright.async_api import async_playwright

import assets_routes
import db

POSTERS_DIR = Path(__file__).parent / "dashboard" / "public" / "posters-qr"
PLANTILLA = (POSTERS_DIR / "poster_plantilla.html").read_text(encoding="utf-8")
MASCOTA_DATA_URI = "data:image/png;base64," + base64.b64encode(
    (POSTERS_DIR / "assets" / "mascota.png").read_bytes()
).decode("ascii")

ANCHO, ALTO = 816, 1056          # 8.5 x 11 in a 96 dpi, igual que generar_posters.py
ESCALA_300DPI = 300 / 96         # PNG listo para imprenta

QR_BASE_DOMAIN = os.getenv("QR_BASE_DOMAIN", "altavision.ai")

# Tres variantes de copy fijas, confirmadas contra las capturas del diseño —
# las tres se generan siempre, no una sola por default (ver plan).
VARIANTES = [
    {
        "nombre": "Búsqueda en tienda",
        "TITULAR_L1": "¿Buscas algo y",
        "TITULAR_L2": "no lo encuentras?",
        "SUBTITULO": "Escanea y te decimos si lo tenemos y en qué pasillo está.",
    },
    {
        "nombre": "Invitación cálida",
        "TITULAR_L1": "¿Dudas?",
        "TITULAR_L2": "Aquí te ayudamos",
        "SUBTITULO": "Pregunta lo que sea, cuando sea. Te respondemos al instante.",
    },
    {
        "nombre": "Afirmativo",
        "TITULAR_L1": "¿No sabes qué",
        "TITULAR_L2": "comprar?",
        "SUBTITULO": "Escanea y pregúntale lo que sea. Te responde al instante.",
    },
]

# Copy que no cambia entre variantes — mismos defaults que tiendas.json.
COPY_FIJO = {
    "ETIQUETA": "Asistente con IA",
    "TAM_TITULAR": 70,
    "CTA": "ESCANÉAME",
    "PIE_1": "Gratis",
    "PIE_2": "Sin descargar apps",
    "PIE_3": "24/7",
}


def _luminancia(hex_color: str) -> float:
    """Luminancia relativa (WCAG). Decide blanco/negro para el titular sin
    pedirle al admin que declare los 6 colores del cartel — solo los 3 de M5."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _texto_sobre(fondo_hex: str) -> str:
    return "#111111" if _luminancia(fondo_hex) > 0.5 else "#FFFFFF"


def _colores(tenant: dict) -> dict:
    fondo = tenant["brand_navbar_bg"] or "#16253D"
    titular = _texto_sobre(fondo)
    return {
        "COLOR_FONDO": fondo,
        "COLOR_ACENTO": tenant["brand_accent"] or "#FF8A2B",
        "COLOR_TITULAR": titular,
        "COLOR_SUB": titular,
        "COLOR_FONDO_PIE": "transparent",
        "COLOR_TEXTO_PIE": tenant["brand_navbar_text"] or titular,
        "COLOR_LINEA_PIE": "rgba(255,255,255,.18)" if titular == "#FFFFFF" else "rgba(0,0,0,.18)",
    }


def _qr_data_uri(url: str) -> str:
    # Mismas opciones que OPTS en dashboard/app/superadmin/qr/qr-card.tsx —
    # si cambian ahí (corrección de errores, margen), cambian aquí también.
    img = qrcode.make(url, error_correction=qrcode.constants.ERROR_CORRECT_H, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


async def _logo_data_uri(url: str | None) -> str:
    if not url:
        return ""
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.get(url)
    r.raise_for_status()
    tipo = r.headers.get("content-type", "image/png").split(";")[0].strip()
    return f"data:{tipo};base64,{base64.b64encode(r.content).decode('ascii')}"


def _html(tokens: dict) -> str:
    html = PLANTILLA
    for clave, valor in tokens.items():
        html = html.replace("{{" + clave + "}}", str(valor))
    return html


async def render_poster_png(tenant: dict, store: dict, variante: dict, browser) -> bytes:
    url = f"https://{tenant['slug']}.{QR_BASE_DOMAIN}/{store['qr_token']}"
    tokens = {
        **COPY_FIJO,
        "TITULAR_L1": variante["TITULAR_L1"],
        "TITULAR_L2": variante["TITULAR_L2"],
        "SUBTITULO": variante["SUBTITULO"],
        "MASCOTA": MASCOTA_DATA_URI,
        "LOGO": await _logo_data_uri(tenant["brand_logo_url"]),
        "QR": _qr_data_uri(url),
        **_colores(tenant),
    }
    html = _html(tokens)
    page = await browser.new_page(
        viewport={"width": ANCHO, "height": ALTO}, device_scale_factor=ESCALA_300DPI
    )
    try:
        await page.set_content(html, wait_until="load")
        await page.wait_for_timeout(600)  # espera a las fuentes, igual que generar_posters.py
        await page.evaluate("document.fonts.ready")
        return await page.locator(".poster").screenshot()
    finally:
        await page.close()


async def regenerate_posters_for_tenant(tenant_id: str) -> None:
    """BackgroundTask desde branding_routes tras un cambio de logo/color: un
    cartel por tienda × variante, subido y registrado en store_assets —
    nunca reemplaza uno existente (mismo append-only de assets_routes), así
    que los carteles anteriores quedan como historial en /admin/impresos."""
    tenant = await db.query_one(
        "SELECT slug, brand_logo_url, brand_accent, brand_navbar_bg, brand_navbar_text"
        " FROM tenants WHERE id = %s",
        (tenant_id,),
    )
    if tenant is None:
        return
    stores = await db.query("SELECT id, qr_token FROM stores WHERE tenant_id = %s", (tenant_id,))
    if not stores:
        return

    etiqueta_fecha = date.today().isoformat()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            for store in stores:
                for variante in VARIANTES:
                    png = await render_poster_png(tenant, store, variante, browser)
                    url = await assets_routes.put_blob(
                        f"assets/{store['id']}-poster.png", png, "image/png"
                    )
                    await assets_routes.insert_asset(
                        store["id"], "poster", f"Auto · {variante['nombre']} · {etiqueta_fecha}", url
                    )
        finally:
            await browser.close()


if __name__ == "__main__":
    # Self-check offline (sin DB, sin red): luminancia, derivación de color y
    # sustitución de tokens — mismo patrón que assets_routes.py/branding_routes.py.
    assert _luminancia("#ffffff") == 1.0
    assert _luminancia("#000000") == 0.0
    assert _texto_sobre("#16253D") == "#FFFFFF"  # fondo oscuro -> texto blanco
    assert _texto_sobre("#F5F5F5") == "#111111"  # fondo claro -> texto oscuro

    tokens = _colores({"brand_navbar_bg": "#16253D", "brand_accent": "#FF8A2B", "brand_navbar_text": "#FFFFFF"})
    assert tokens["COLOR_ACENTO"] == "#FF8A2B"
    assert tokens["COLOR_TITULAR"] == "#FFFFFF"

    html = _html(
        {
            **COPY_FIJO,
            **VARIANTES[0],
            "MASCOTA": "x",
            "LOGO": "",
            "QR": "y",
            **_colores({"brand_navbar_bg": "#000000", "brand_accent": "#fff", "brand_navbar_text": "#fff"}),
        }
    )
    assert "{{" not in html
    assert "¿Buscas algo y" in html

    assert len(VARIANTES) == 3 and len({v["nombre"] for v in VARIANTES}) == 3
    assert MASCOTA_DATA_URI.startswith("data:image/png;base64,")
    print("poster_gen offline OK")
