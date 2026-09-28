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
from pdfminer.layout import LTTextContainer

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
    pegaba palabras ("librede", "utilizaruna"). pdfminer agrupa por posición en la página."""
    try:
        return ["".join(el.get_text() for el in pagina if isinstance(el, LTTextContainer))
                for pagina in extract_pages(io.BytesIO(pdf))]
    except Exception as e:  # pdfminer truena con tipos distintos según qué tan roto venga el archivo
        raise HTTPException(400, f"no se pudo leer el PDF: {e}")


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
                                      productos_de_ficha(body.paginas), minusculas_de_ficha(body.paginas))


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
