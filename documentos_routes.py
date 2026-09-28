"""Fichas técnicas en PDF (M13 de PLAN-DASHBOARD.md). Solo superadmin: sube el PDF,
revisa el texto de cada página y escoge por tienda cuáles aplican. El asistente las
lee con agent.consultar_fichas y las cita con agent.mandar_a_vendedor_con_ficha.

Subir es en dos pasos, como el CSV del catálogo (dry_run): /extraer regresa el texto
por página sin tocar la DB; el superadmin lo corrige en la pantalla y POST /documentos
guarda el PDF con ESE texto -- contra él se validan las citas del asistente.

Una página = un chunk: las fichas son cortas (Retex: 5-6 páginas) y el link abre el
PDF en la página citada. Sin OCR: una página escaneada sale vacía y se avisa.
"""
import base64
import io
import re
import uuid
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from pdfminer.high_level import extract_pages
from pdfminer.layout import LAParams, LTFigure, LTTextContainer, LTTextLine

import agent
import auth
import db
import embeddings

router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_superadmin)])
# Subir y extraer: los llama el navegador directo (ticket), no el servidor de Next -- ver auth.crear_ticket.
subida_router = APIRouter(prefix="/api/admin", dependencies=[Depends(auth.require_superadmin_o_ticket)])
public_router = APIRouter()

# Los catálogos de producto pesan: Protexa 24 MB, Dica 22 MB. Llegan directo a Railway (ver arriba).
MAX_PDF_BYTES = 50 * 1024 * 1024
MIN_CARACTERES = 20  # menos que esto en una página = escaneada o de puras imágenes


def extraer_paginas(pdf: bytes) -> list[str]:
    """Texto de cada página del PDF, en orden. 400 si no es un PDF que se pueda leer.

    pdfminer.six y no pypdf: pypdf saca el texto en el orden en que el PDF lo dibuja, y en las
    fichas de Retex los títulos de las franjas azules se dibujan antes que los párrafos -- salían
    todos juntos arriba de la página, lejos de su sección. Su modo "layout" los acomodaba pero
    pegaba palabras ("librede", "utilizaruna"). pdfminer agrupa por posición en la página.

    char_margin=6 (default 2): en texto justificado (Protexa) el hueco entre palabras pasaba de 2
    anchos de letra y pdfminer partía el renglón en pedazos que salían revueltos ("resistencia al
    paso de / resistencia al intemperismo. / la humedad y excelente"). Probado en Protexa, Retex,
    Aquaplas y EMMSA sin pegar columnas: el hueco entre columnas es más ancho que 6 letras.

    all_texts=True: arma también el texto dentro de figuras (ver _cajas_de_texto)."""
    try:
        return [_texto_de_pagina(pagina)
                for pagina in extract_pages(io.BytesIO(pdf), laparams=LAParams(char_margin=6, all_texts=True))]
    except Exception as e:  # pdfminer truena con tipos distintos según qué tan roto venga el archivo
        raise HTTPException(400, f"no se pudo leer el PDF: {e}")


MAX_CELDA = 40  # caracteres; un renglón más largo es prosa, no celda
MIN_FILAS_TABLA = 3  # filas con 2+ celdas para tomarlo como tabla


def _centro(linea):
    return (linea.y0 + linea.y1) / 2


def _es_celda(linea):
    # Texto rotado (el "Pág." vertical de Retex) sale una letra por renglón: no es celda.
    t = linea.get_text().strip()
    return bool(t) and not (len(t) == 1 and not t.isdigit())


def _es_parrafo(lineas):
    # Una columna angosta de texto sigue la oración en el renglón de abajo ("asegura un / cierre
    # perfecto"): varios renglones empiezan en minúscula. Las celdas de una tabla casi nunca.
    siguen = sum(l.get_text().strip()[:1].islower() for l in lineas[1:])
    return len(lineas) > 1 and siguen >= max(1, 0.4 * (len(lineas) - 1))


def _tablas(cajas):
    """Tablas de la página como listas de filas; cada fila, sus renglones de izquierda a derecha.

    pdfminer agrupa por columna: una tabla salía como todas las etiquetas, luego todos los valores
    ("Secado tacto / Secado total / … / 30 minutos / 2-4 horas") y el modelo tenía que emparejarlos
    contando. Aquí se juntan los renglones cortos que quedan a la misma altura. Celda = renglón de
    una caja de puros renglones cortos que no sea un párrafo angosto. Tabla = MIN_FILAS_TABLA o más
    filas seguidas de 2+ celdas; las filas de una celda en medio ("Tiempo de secado") entran.
    Probado en Protexa, Retex, Aquaplas y EMMSA. pdfplumber (extract_tables) se probó y parte las
    palabras a la mitad: estas tablas no tienen líneas dibujadas.
    ponytail: una tabla con celdas de más de MAX_CELDA letras queda por columnas, como antes."""
    celdas = []
    for caja in cajas:
        lineas = [l for l in caja if isinstance(l, LTTextLine) and _es_celda(l)]
        if lineas and all(len(l.get_text().strip()) <= MAX_CELDA for l in lineas) and not _es_parrafo(lineas):
            celdas += lineas
    filas = []
    for l in sorted(celdas, key=lambda l: -_centro(l)):
        if filas and abs(_centro(filas[-1][0]) - _centro(l)) <= 0.5 * min(l.height, filas[-1][0].height):
            filas[-1].append(l)
        else:
            filas.append([l])
    tablas, actual = [], []

    def cerrar():
        while actual and len(actual[-1]) < 2:
            actual.pop()
        if sum(len(f) >= 2 for f in actual) >= MIN_FILAS_TABLA:
            tablas.append(list(actual))
        actual.clear()

    for f in filas:
        if actual and _centro(actual[-1][0]) - _centro(f[0]) > 3 * f[0].height:
            cerrar()  # hueco grande: se acabó la tabla
        if actual or len(f) >= 2:
            actual.append(sorted(f, key=lambda l: l.x0))
    cerrar()
    return tablas


def _cajas_de_texto(elementos):
    for el in elementos:
        if isinstance(el, LTTextContainer):
            yield el
        elif isinstance(el, LTFigure):
            yield from _cajas_de_texto(el)


def _texto_de_pagina(pagina):
    """El texto de la página en el orden de pdfminer, con cada tabla fila por fila
    ("Secado tacto | 30 minutos") en el lugar de su primera celda.

    Las fichas hechas en Canva (Kleb) meten todo el texto dentro de figuras y salían vacías.
    ponytail: el texto de las figuras solo se usa si fuera de ellas casi no hay; en Retex y
    Aquaplas son etiquetas de diagramas que movían el orden. Si hace falta, usarlo siempre."""
    cajas = [el for el in pagina if isinstance(el, LTTextContainer)]
    if sum(len(c.get_text().strip()) for c in cajas) < MIN_CARACTERES:
        cajas = list(_cajas_de_texto(pagina))
    tablas = _tablas(cajas)
    en_tabla = {id(l) for t in tablas for f in t for l in f}
    caja_de = {id(l): i for i, c in enumerate(cajas) for l in c}
    tabla_en_caja = {}
    for t in tablas:
        primera = min(caja_de[id(l)] for f in t for l in f)
        tabla_en_caja.setdefault(primera, []).append(
            "".join(" | ".join(" ".join(l.get_text().split()) for l in f) + "\n" for f in t))
    partes = []
    for i, caja in enumerate(cajas):
        partes += tabla_en_caja.get(i, [])
        partes.append("".join(l.get_text() for l in caja if id(l) not in en_tabla))
    # Texto justificado (Protexa): el hueco estirado entre palabras sale como 2+ espacios.
    return re.sub(r"[ \t]{2,}", " ", "".join(partes))


def _clave_de_linea(linea):
    # "Pág. 3 / 5" y "Pág. 4 / 5" son el mismo pie: los números no cuentan.
    return re.sub(r"\d+", "#", " ".join(linea.split()).lower())


def limpiar_paginas(paginas: list[str]) -> list[str]:
    """Quita encabezados y pies: las líneas que salen en la mitad o más de las páginas
    (en Retex: "Elaboró…", "Conm…", "www.retex.com.mx", "Pág. N / 6"). Con menos de 3
    páginas no quita nada -- una línea repetida en 2 de 2 puede ser contenido.
    ponytail: por línea completa; un pie que pypdf pega a una línea de texto se queda."""
    if len(paginas) < 3:
        return [p.strip() for p in paginas]
    en_cuantas = Counter(k for p in paginas for k in {_clave_de_linea(l) for l in p.splitlines() if l.strip()})
    repetidas = {k for k, n in en_cuantas.items() if n >= len(paginas) / 2}
    return ["\n".join(l.rstrip() for l in p.splitlines() if l.strip() and _clave_de_linea(l) not in repetidas)
            for p in paginas]


_MAYUSCULAS = re.compile(r"\b[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ\-]{3,}\b")


def productos_de_ficha(paginas: list[str]) -> list[str]:
    """Nombres de producto que escribe la ficha: palabras en MAYÚSCULAS dentro de un renglón que
    también trae minúsculas ("aplique SELLOTEX GRIS a razón de…") -- los títulos de sección son
    renglones enteros en mayúsculas y no cuentan -- y que en la ficha van casi siempre en
    mayúsculas (>= 80%): "HUMEDAD" o "JUNTAS" salen así a veces, pero casi siempre en minúsculas.
    Con las 49 fichas de Retex salen ~60, casi todos productos (SELLOTEX, SELLOFLEX, AQUAPLUG…);
    se cuelan unos pocos que no (CISTERNAS), sin daño: solo empujan páginas que los traen.
    ponytail: supone que la marca escribe sus productos en mayúsculas; el catálogo de la tienda
    es la otra fuente (agent._vocabulario_de_productos) para las marcas que no."""
    dentro, mayus, total = set(), Counter(), Counter()
    for texto in paginas:
        for renglon in texto.splitlines():
            if re.search(r"[a-záéíóúñ]{3,}", renglon):
                dentro |= {m.group(0) for m in _MAYUSCULAS.finditer(renglon)}
        for palabra in re.findall(r"\b[A-Za-zÁÉÍÓÚÑáéíóúñ\-]{4,}\b", texto):
            total[palabra.lower()] += 1
            mayus[palabra.lower()] += palabra.isupper()
    return sorted({p.lower() for p in dentro if mayus[p.lower()] >= 0.8 * total[p.lower()]})


def minusculas_de_ficha(paginas: list[str]) -> list[str]:
    """Palabras (4+ letras, sin acentos) que la ficha usa al menos una vez en minúsculas: son palabras
    normales ("agua", "piso"). agent._vocabulario_de_productos las descarta como nombres de producto."""
    return sorted({agent._fold(w) for t in paginas for w in re.findall(r"\b[a-záéíóúñü]{4,}\b", t)})


def palabras_de_ficha(paginas: list[str]) -> list[str]:
    """Todas las palabras (4+ letras, sin acentos) de la ficha, en cualquier mayúscula/minúscula."""
    return sorted({agent._fold(w) for t in paginas for w in re.findall(r"\b[A-Za-zÁÉÍÓÚÑÜáéíóúñü]{4,}\b", t)})


def avisos(paginas: list[str]) -> list[str]:
    return [f"Página {n}: casi no trae texto (¿escaneada o de puras imágenes?). Si no sirve, déjala vacía."
            for n, p in enumerate(paginas, start=1) if len(p.strip()) < MIN_CARACTERES]


def _uuid(documento_id: str) -> str:
    # Un id que no es uuid truena en el cast de Postgres (500): mejor 404 aquí.
    try:
        return str(uuid.UUID(documento_id))
    except ValueError:
        raise HTTPException(404, "documento no encontrado")


async def _pdf_del_body(request: Request) -> bytes:
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "no llegó ningún archivo")
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(413, "el PDF pasa de 50 MB")
    return raw


@router.post("/documentos/ticket")
async def ticket_de_subida(user: dict = Depends(auth.require_superadmin)):
    """Lo pide el servidor de Next (con el token del superadmin) y se lo pasa al navegador."""
    return {"ticket": auth.crear_ticket(user["email"]), "vence_en": auth.TICKET_TTL}


@subida_router.post("/documentos/extraer")
async def extraer(request: Request):
    """Body = el PDF crudo (application/pdf, sin multipart). No guarda nada."""
    paginas = limpiar_paginas(extraer_paginas(await _pdf_del_body(request)))
    return {"paginas": paginas, "warnings": avisos(paginas)}


class DocumentoIn(BaseModel):
    marca: str = Field(min_length=1, max_length=100)
    titulo: str = Field(min_length=1, max_length=200)
    pdf_base64: str
    # Una entrada por página del PDF, ya revisada. Vacía = esa página no se guarda.
    paginas: list[str]


@subida_router.post("/documentos", status_code=201)
async def crear_documento(body: DocumentoIn):
    try:
        pdf = base64.b64decode(body.pdf_base64, validate=True)
    except ValueError:
        raise HTTPException(400, "pdf_base64 no es base64 válido")
    if len(pdf) > MAX_PDF_BYTES:
        raise HTTPException(413, "el PDF pasa de 50 MB")
    # El texto tiene que ser de ESTE PDF, página por página: el link abre el PDF en
    # el número de página que se cita.
    total = len(extraer_paginas(pdf))
    if len(body.paginas) != total:
        raise HTTPException(400, f"el PDF tiene {total} páginas y llegaron {len(body.paginas)}")
    if not any(p.strip() for p in body.paginas):
        raise HTTPException(400, "todas las páginas están vacías")
    # Un vector por página no vacía (búsqueda híbrida). Sin VOYAGE_API_KEY o si Voyage falla se
    # guarda igual, sin vectores: `python embeddings.py` los calcula después.
    titulo = body.titulo.strip()
    vectores = await embeddings.vectorizar(
        [embeddings.texto_de_pagina(titulo, p.strip()) for p in body.paginas if p.strip()], "document")
    return await db.guardar_documento(body.marca.strip(), titulo, pdf, body.paginas, vectores,
                                      productos_de_ficha(body.paginas), minusculas_de_ficha(body.paginas),
                                      palabras_de_ficha(body.paginas))


@router.get("/documentos")
async def listar():
    return await db.listar_documentos()


@router.delete("/documentos/{documento_id}", status_code=204)
async def borrar(documento_id: str):
    if not await db.borrar_documento(_uuid(documento_id)):
        raise HTTPException(404, "documento no encontrado")


class AsignacionIn(BaseModel):
    documento_ids: list[str]


@router.get("/stores/{sid}/documentos")
async def de_tienda(sid: str):
    return {"documento_ids": await db.documentos_de_tienda(sid)}


@router.put("/stores/{sid}/documentos")
async def asignar(sid: str, body: AsignacionIn):
    # Tarda hasta 60s en llegar al chat: el caché de load_store_by_token no se invalida,
    # igual que el perfil y los ajustes del asistente.
    if await db.query_one("SELECT id FROM stores WHERE id = %s", (sid,)) is None:
        raise HTTPException(404, "tienda no encontrada")
    return {"documento_ids": await db.asignar_documentos(sid, body.documento_ids)}


@public_router.get("/public/documentos/{documento_id}.pdf")
async def pdf_publico(documento_id: str):
    """El PDF que abre el cliente desde el chat. Público como /public/config: son fichas que
    el fabricante ya publica, y el id es un uuid que solo sale en el link del asistente."""
    pdf = await db.pdf_de_documento(_uuid(documento_id))
    if pdf is None:
        raise HTTPException(404, "documento no encontrado")
    return Response(pdf, media_type="application/pdf",
                    headers={"Cache-Control": "public, max-age=86400", "Content-Disposition": "inline"})
