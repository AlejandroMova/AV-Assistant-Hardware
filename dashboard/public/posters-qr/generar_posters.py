#!/usr/bin/env python3
"""
Genera un póster por tienda a partir de poster_plantilla.html.

Cada tienda define su QR, su logo y sus colores en tiendas.json.
Las imágenes se incrustan en base64, así que el HTML y el PNG/PDF
resultantes son autocontenidos.

Uso:
    pip install playwright && playwright install chromium
    python generar_posters.py                  # PNG a 300 dpi
    python generar_posters.py --formato pdf    # PDF carta
    python generar_posters.py --formato html   # solo HTML (sin Playwright)

Estructura esperada:
    plantilla/
      poster_plantilla.html
      tiendas.json
      generar_posters.py
      qr/<tienda>.png
    assets/
      mascota.png
      logo-americas.png
"""

import argparse
import base64
import json
import mimetypes
from pathlib import Path

BASE = Path(__file__).resolve().parent
PLANTILLA = BASE / "poster_plantilla.html"
CONFIG = BASE / "tiendas.json"
SALIDA = BASE / "salida"

# Claves cuyo valor es una ruta de imagen y hay que incrustar en base64
CLAVES_IMAGEN = ("LOGO", "QR", "MASCOTA")

ANCHO, ALTO = 816, 1056          # 8.5 x 11 in a 96 dpi
ESCALA_300DPI = 300 / 96         # 3.125 -> PNG listo para imprenta


def a_data_uri(ruta: str) -> str:
    """Convierte una ruta de imagen en data URI. Si ya es data:/http:, la deja igual."""
    if ruta.startswith(("data:", "http://", "https://")):
        return ruta
    archivo = (BASE / ruta).resolve()
    if not archivo.exists():
        raise FileNotFoundError(f"No encuentro la imagen: {archivo}")
    tipo = mimetypes.guess_type(archivo.name)[0] or "image/png"
    datos = base64.b64encode(archivo.read_bytes()).decode("ascii")
    return f"data:{tipo};base64,{datos}"


def construir_html(valores: dict) -> str:
    html = PLANTILLA.read_text(encoding="utf-8")
    for clave, valor in valores.items():
        html = html.replace("{{" + clave + "}}", str(valor))
    # Avisa si quedó algún token sin sustituir
    if "{{" in html:
        sobrantes = {t.split("}}")[0] for t in html.split("{{")[1:]}
        print(f"  ! tokens sin valor: {', '.join(sorted(sobrantes))}")
    return html


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--formato", choices=["png", "pdf", "html"], default="png")
    ap.add_argument("--tienda", help="genera solo esta tienda (por nombre)")
    args = ap.parse_args()

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    defaults = cfg.get("defaults", {})
    tiendas = cfg["tiendas"]
    if args.tienda:
        tiendas = [t for t in tiendas if t.get("nombre") == args.tienda]
        if not tiendas:
            raise SystemExit(f"No hay una tienda llamada {args.tienda!r} en tiendas.json")

    SALIDA.mkdir(exist_ok=True)

    pagina = navegador = pw = None
    if args.formato in ("png", "pdf"):
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        navegador = pw.chromium.launch()
        pagina = navegador.new_page(
            viewport={"width": ANCHO, "height": ALTO},
            device_scale_factor=ESCALA_300DPI if args.formato == "png" else 1,
        )

    try:
        for tienda in tiendas:
            nombre = tienda["nombre"]
            print(f"- {nombre}")
            valores = {**defaults, **tienda}
            for clave in CLAVES_IMAGEN:
                if clave in valores:
                    valores[clave] = a_data_uri(valores[clave])

            html = construir_html(valores)
            destino_html = SALIDA / f"{nombre}.html"
            destino_html.write_text(html, encoding="utf-8")

            if args.formato == "html":
                continue

            pagina.set_content(html, wait_until="load")
            pagina.wait_for_timeout(600)          # espera a las fuentes
            pagina.evaluate("document.fonts.ready")

            if args.formato == "png":
                pagina.locator(".poster").screenshot(path=str(SALIDA / f"{nombre}.png"))
            else:
                pagina.pdf(
                    path=str(SALIDA / f"{nombre}.pdf"),
                    width="8.5in", height="11in",
                    print_background=True,
                    margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
                )
    finally:
        if navegador:
            navegador.close()
        if pw:
            pw.stop()

    print(f"\nListo. Archivos en {SALIDA}")


if __name__ == "__main__":
    main()
