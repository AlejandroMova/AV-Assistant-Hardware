"""Documentos de una cotización: PDF (fpdf2) y — más adelante — XLSX (openpyxl).

Renderizar es puro; descargar imágenes es aparte. Esa separación es lo que hace
render_pdf testeable offline sin red: se le pasa un dict de imágenes ya resueltas
(o vacío) y produce bytes de todas formas — una imagen caída nunca tumba el
documento, la celda se queda con un placeholder.

fpdf2 y no WeasyPrint/Playwright: puro Python, sin librerías de sistema (Railway
no necesita pango/cairo ni un browser para un documento de una página).
"""
import asyncio
import io
import logging
from datetime import date

import httpx

log = logging.getLogger("altavision.quoting.docs")

IMG_TIMEOUT = 5.0
MAX_IMG_BYTES = 2 * 1024 * 1024
IMG_SEM = asyncio.Semaphore(8)


async def fetch_images(urls: list[str]) -> dict[str, bytes]:
    """URL -> bytes, saltando lo que falle. El campo `image` del catálogo es una
    URL cualquiera — las del CSV semilla son proxies de Brave y no todo catálogo
    real tendrá URLs tan estables. Content-type que no sea image/* o payload que
    pase de MAX_IMG_BYTES se descarta igual que un timeout: ninguna imagen caída
    puede tumbar la generación del documento."""
    out: dict[str, bytes] = {}

    async def uno(cliente, url):
        async with IMG_SEM:
            try:
                r = await cliente.get(url, timeout=IMG_TIMEOUT, follow_redirects=True)
                ct = r.headers.get("content-type", "")
                if r.status_code == 200 and ct.startswith("image/") and len(r.content) <= MAX_IMG_BYTES:
                    out[url] = r.content
            except Exception as e:
                log.warning("no se pudo bajar imagen %s: %s", url, e)

    urls = [u for u in dict.fromkeys(urls) if u]  # dedup, preserva orden, sin None/""
    async with httpx.AsyncClient() as cliente:
        await asyncio.gather(*(uno(cliente, u) for u in urls))
    return out


LOGO_H = 14
COL = {"img": 16, "desc": 88, "qty": 18, "price": 28, "total": 28}  # mm, suman ~178 (carta menos márgenes)


def _money(v) -> str:
    return f"${v:,.2f}"


def render_pdf(quote: dict, tenant: dict, totals: dict, images: dict[str, bytes]) -> bytes:
    """quote: fila de `quotes` (dict). tenant: fila de `tenants` (necesita al menos
    name, quote_from, brand_logo_url — el logo mismo no se descarga aquí, solo se
    referencia si ya viene en `images`). totals: quotes.compute_totals(...).
    images: url -> bytes, de fetch_images (o {} si no hubo red — ver arriba)."""
    from fpdf import FPDF, XPos, YPos

    pdf = FPDF(format="letter", unit="mm")
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    pdf.set_margins(15, 15, 15)

    # --- Membrete ---
    logo = images.get(tenant.get("brand_logo_url") or "")
    if logo:
        pdf.image(io.BytesIO(logo), x=15, y=15, h=LOGO_H)
        pdf.set_xy(15, 15 + LOGO_H + 2)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 7, tenant["name"], new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    for linea in (tenant.get("quote_from") or "").splitlines():
        pdf.cell(0, 4.5, linea, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- Folio / fechas, alineado a la derecha del membrete ---
    pdf.set_xy(-90, 15)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(75, 6, f"QUOTE {quote['number']}", new_x=XPos.LEFT, new_y=YPos.NEXT, align="R")
    pdf.set_x(-90)
    pdf.set_font("Helvetica", "", 9)
    fecha = (quote.get("created_at") or date.today())
    fecha_s = fecha.date().isoformat() if hasattr(fecha, "date") else str(fecha)
    pdf.cell(75, 5, f"Date: {fecha_s}", new_x=XPos.LEFT, new_y=YPos.NEXT, align="R")
    pdf.set_x(-90)
    if quote.get("valid_until"):
        pdf.cell(75, 5, f"Valid until: {quote['valid_until']}", new_x=XPos.LEFT, new_y=YPos.NEXT, align="R")

    pdf.ln(6)

    # --- Bloque de cliente ---
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 5, "Quote for:", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 5, quote.get("client_name") or "—", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if quote.get("client_company"):
        pdf.cell(0, 5, quote["client_company"], new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    contacto = " / ".join(x for x in (quote.get("client_email"), quote.get("client_phone")) if x)
    if contacto:
        pdf.cell(0, 5, contacto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)

    # --- Encabezado de tabla ---
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(235, 235, 235)
    pdf.cell(COL["img"], 7, "", border=1, fill=True)
    pdf.cell(COL["desc"], 7, "Description", border=1, fill=True)
    pdf.cell(COL["qty"], 7, "Qty", border=1, fill=True, align="C")
    pdf.cell(COL["price"], 7, "Unit price", border=1, fill=True, align="R")
    pdf.cell(COL["total"], 7, "Total", border=1, fill=True, align="R")
    pdf.ln()

    # --- Líneas ---
    pdf.set_font("Helvetica", "", 9)
    row_h = 16
    for line in quote["lines"]:
        y0 = pdf.get_y()
        if y0 + row_h > pdf.page_break_trigger:
            pdf.add_page()
            y0 = pdf.get_y()
        x0 = pdf.get_x()

        pdf.rect(x0, y0, COL["img"], row_h)
        img = images.get(line.get("image") or "")
        if img:
            try:
                pdf.image(io.BytesIO(img), x=x0 + 1, y=y0 + 1, w=COL["img"] - 2, h=row_h - 2)
            except Exception:
                pass  # bytes corruptos o formato que fpdf2/Pillow no reconoce: celda vacía, no crash
        pdf.set_xy(x0 + COL["img"], y0)

        desc = line["description"]
        if line.get("sku"):
            desc = f"{desc}\n{line['sku']}"
        pdf.multi_cell(COL["desc"], row_h / 2 if "\n" in desc else row_h, desc, border=1)

        pdf.set_xy(x0 + COL["img"] + COL["desc"], y0)
        pdf.cell(COL["qty"], row_h, str(line["qty"]), border=1, align="C")
        pdf.cell(COL["price"], row_h, _money(line["unit_price"]), border=1, align="R")
        pdf.cell(COL["total"], row_h, _money(line["qty"] * line["unit_price"]), border=1, align="R")
        pdf.set_xy(x0, y0 + row_h)

    pdf.ln(4)

    # --- Totales, alineados a la derecha ---
    pdf.set_font("Helvetica", "", 10)
    for etiqueta, valor in (
        ("Subtotal", totals["subtotal"]),
        (f"Discount ({quote.get('discount_pct') or 0}%)", -totals["discount"]),
        (f"Sales tax ({float(quote.get('tax_rate') or 0):.3f}%)", totals["tax"]),
    ):
        pdf.set_x(-90)
        pdf.cell(60, 6, etiqueta)
        pdf.cell(30, 6, _money(valor), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(-90)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(60, 7, "Total")
    pdf.cell(30, 7, _money(totals["total"]), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if quote.get("terms"):
        pdf.ln(6)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4, f"Terms: {quote['terms']}")

    return bytes(pdf.output())


def render_xlsx(quote: dict, tenant: dict, totals: dict, images: dict[str, bytes]) -> bytes:
    """Mismo contrato que render_pdf: puro, sin red, una imagen faltante deja la
    celda vacía en vez de tronar. openpyxl y no xlsxwriter porque también LEE — el
    día que un cliente pida "usa nuestra plantilla .xlsx" es un cambio de función,
    no de librería."""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Quote"

    ws["A1"] = tenant["name"]
    ws["A1"].font = Font(bold=True, size=14)
    for i, linea in enumerate((tenant.get("quote_from") or "").splitlines(), start=2):
        ws.cell(row=i, column=1, value=linea)

    ws["E1"] = f"QUOTE {quote['number']}"
    ws["E1"].font = Font(bold=True, size=12)
    fecha = quote.get("created_at")
    ws["E2"] = f"Date: {fecha.date().isoformat() if hasattr(fecha, 'date') else (fecha or '')}"
    ws["E3"] = f"Valid until: {quote.get('valid_until') or ''}"

    fila = 6
    ws.cell(row=fila, column=1, value="Quote for:").font = Font(bold=True)
    ws.cell(row=fila + 1, column=1, value=quote.get("client_name") or "—")
    if quote.get("client_company"):
        ws.cell(row=fila + 2, column=1, value=quote["client_company"])

    fila += 5
    headers = ["", "Description", "SKU", "Qty", "Unit price", "Line total"]
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=fila, column=c, value=h)
        cell.font = Font(bold=True)
    ws.row_dimensions[fila].height = 18
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 45

    inicio_lineas = fila + 1
    r = inicio_lineas
    for line in quote["lines"]:
        ws.row_dimensions[r].height = 60
        img = images.get(line.get("image") or "")
        if img:
            try:
                xi = XLImage(io.BytesIO(img))
                xi.width = xi.height = 60
                xi.anchor = f"A{r}"
                ws.add_image(xi)
            except Exception:
                pass  # formato que openpyxl/Pillow no reconoce: celda vacía, no crash
        ws.cell(row=r, column=2, value=line["description"]).alignment = Alignment(vertical="center", wrap_text=True)
        ws.cell(row=r, column=3, value=line.get("sku") or "")
        ws.cell(row=r, column=4, value=line["qty"])
        ws.cell(row=r, column=5, value=line["unit_price"]).number_format = "$#,##0.00"
        ws.cell(row=r, column=6, value=line["qty"] * line["unit_price"]).number_format = "$#,##0.00"
        r += 1

    r += 1
    for etiqueta, valor in (
        ("Subtotal", totals["subtotal"]),
        (f"Discount ({quote.get('discount_pct') or 0}%)", -totals["discount"]),
        (f"Sales tax ({float(quote.get('tax_rate') or 0):.3f}%)", totals["tax"]),
        ("Total", totals["total"]),
    ):
        ws.cell(row=r, column=5, value=etiqueta).font = Font(bold=(etiqueta == "Total"))
        c = ws.cell(row=r, column=6, value=valor)
        c.number_format = "$#,##0.00"
        c.font = Font(bold=(etiqueta == "Total"))
        r += 1

    if quote.get("terms"):
        r += 1
        ws.cell(row=r, column=1, value=f"Terms: {quote['terms']}")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


if __name__ == "__main__":
    # Self-check offline: SIN red. images={} a propósito — es el caso "todas las
    # imágenes fallaron", que nunca debe tronar ni dejar la celda a medias.
    import quotes as quotes_math

    quote = {
        "number": "Q-2026-TEST", "created_at": date(2026, 1, 15), "valid_until": date(2026, 2, 14),
        "client_name": "Jane Doe", "client_company": "Doe Contracting", "client_email": "jane@doe.co",
        "client_phone": None, "discount_pct": 5, "tax_rate": 8.25,
        "terms": "Net 30. Prices valid for 30 days.",
        "lines": [
            {"kind": "catalog", "sku": "PT-2002", "description": "Exterior paint, blue, 1 gal",
             "qty": 2, "unit_price": 29.99, "image": "http://example.invalid/paint.jpg"},
            {"kind": "manual", "sku": None, "description": "Installation labor", "qty": 8, "unit_price": 95, "image": None},
        ],
    }
    totals = quotes_math.compute_totals(quote["lines"], quote["discount_pct"], quote["tax_rate"])
    tenant = {"name": "Gulf Coast Supply", "quote_from": "1200 Industrial Blvd, Houston, TX", "brand_logo_url": None}

    pdf_bytes = render_pdf(quote, tenant, totals, images={})  # sin red, todas las imágenes "fallan"
    assert pdf_bytes[:5] == b"%PDF-", pdf_bytes[:10]
    assert len(pdf_bytes) > 1000, "PDF sospechosamente chico"

    # Con una imagen fake sí presente, tampoco debe tronar.
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 30, 30)).save(buf, format="PNG")
    pdf2 = render_pdf(quote, tenant, totals, images={"http://example.invalid/paint.jpg": buf.getvalue()})
    assert pdf2[:5] == b"%PDF-"

    xlsx_bytes = render_xlsx(quote, tenant, totals, images={})
    assert xlsx_bytes[:2] == b"PK", xlsx_bytes[:4]  # zip magic — un .xlsx es un zip
    assert len(xlsx_bytes) > 1000

    xlsx2 = render_xlsx(quote, tenant, totals, images={"http://example.invalid/paint.jpg": buf.getvalue()})
    assert xlsx2[:2] == b"PK"

    print(f"quoting_docs offline OK — PDF {len(pdf_bytes)}B, XLSX {len(xlsx_bytes)}B")
