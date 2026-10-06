"""API del producto de cotizaciones. Nivel: admin (y superadmin con ?tenant_id=).

Frontera de tenant igual que en todo el proyecto: el tenant sale del usuario, nunca
del request — excepto el superadmin, que sí lo pasa explícito (mismo patrón que
branding_routes._resolve_tenant).

DÓNDE SE CORTA POR CRÉDITOS (plans.py: "el backend enforcea; el frontend solo
esconde"): crear una cotización cobra 1 crédito y sin saldo da 402. Editar, refinar
y re-descargar son GRATIS y funcionan con saldo 0 — quien se quedó sin créditos
todavía puede corregir y volver a bajar lo que ya pagó.

402 y no 403 a propósito: el frontend distingue "sin créditos" de "plan equivocado"
por el status, sin comparar strings de mensaje.

PII: client_name/company/email/phone son datos de un TERCERO (el cliente del
retailer). No se loggean nunca — no meter el body en un log.info.
"""
import logging
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

import auth
import db
import plans
import quotes as quotes_math
import quoting_agent
import quoting_docs

log = logging.getLogger("altavision.quoting")

router = APIRouter(prefix="/api/quotes", dependencies=[Depends(auth.require_admin)])  # solo admin/superadmin, nunca "user"

MAX_LINES = 100


class QuoteIn(BaseModel):
    """Las 3 preguntas del wizard. Los datos del cliente NO van aquí: el agente no
    los necesita para cotizar, y pedirlos antes de saber si la cotización sirve es
    fricción. Se capturan en el editor, junto al aviso de privacidad."""
    request: str = Field(min_length=3, max_length=4000)
    budget: str | None = Field(None, max_length=200)
    preferences: str | None = Field(None, max_length=2000)
    store_id: str | None = None


class QuoteLine(BaseModel):
    kind: str = "manual"
    sku: str | None = None
    description: str = Field(min_length=1, max_length=300)
    qty: float = Field(ge=0, le=1_000_000)
    unit_price: float = Field(ge=0, lt=1e7)
    list_price: float | None = None
    image: str | None = Field(None, max_length=2000)
    discount_pct: float = Field(0, ge=0, le=100)
    note: str | None = Field(None, max_length=300)


class QuoteEdit(BaseModel):
    """Lo que el vendedor puede cambiar en el editor. Aquí SÍ puede fijar cualquier
    precio: es su cotización y su margen — el tope de 1e7 solo evita un dedazo que
    imprima un documento absurdo."""
    lines: list[QuoteLine] = Field(default_factory=list, max_length=MAX_LINES)
    client_name: str | None = Field(None, max_length=200)
    client_company: str | None = Field(None, max_length=200)
    # Sin EmailStr: no vale traerse `email-validator` como dependencia por un campo
    # que además es opcional y lo teclea un humano que ya conoce a su cliente.
    client_email: str | None = Field(None, max_length=200)
    client_phone: str | None = Field(None, max_length=50)
    discount_pct: float = Field(0, ge=0, le=100)
    tax_rate: float = Field(0, ge=0, le=99.999)
    valid_until: date | None = None
    terms: str | None = Field(None, max_length=4000)
    summary: str | None = Field(None, max_length=4000)


class RefineIn(BaseModel):
    instruction: str = Field(min_length=3, max_length=2000)


class SettingsIn(BaseModel):
    quote_from: str | None = Field(None, max_length=2000)
    quote_tax_rate: float = Field(0, ge=0, le=99.999)
    quote_terms: str | None = Field(None, max_length=4000)


async def _tenant(user: dict, tenant_id: str | None = None) -> dict:
    """El tenant del usuario + gate de producto. 403 si su plan no trae `quoting` —
    un tenant `esencial` que adivine la URL no obtiene nada.

    Se gatea por la FEATURE, no por `plan == "quoting"`: así un plan futuro que
    traiga los dos productos entra sin tocar esta función."""
    if user["role"] == "superadmin":
        if not tenant_id:
            raise HTTPException(400, "falta ?tenant_id=")
    else:
        if tenant_id and tenant_id != user["tenant_id"]:
            raise HTTPException(403, "ese tenant no es el tuyo")
        tenant_id = user["tenant_id"]
    if not tenant_id:
        raise HTTPException(403, "usuario sin tenant")

    row = await db.query_one(
        "SELECT id, name, plan, credits, quote_from, quote_tax_rate, quote_terms"
        "  FROM tenants WHERE id = %s",
        (tenant_id,),
    )
    if row is None:
        raise HTTPException(404, "tenant no encontrado")
    if user["role"] != "superadmin" and not plans.has(row["plan"], "quoting"):
        raise HTTPException(403, "tu plan no incluye cotizaciones")

    await db.refill_credits(tenant_id)  # mesada mensual perezosa; demo (NULL) no recarga
    return row


async def _quote(qid: str, tenant: dict) -> dict:
    row = await db.query_one(
        "SELECT * FROM quotes WHERE id = %s AND tenant_id = %s", (qid, tenant["id"])
    )
    if row is None:
        raise HTTPException(404, "cotización no encontrada")
    return row


async def _store_id(tenant: dict, pedido: str | None) -> str:
    """La tienda de la que sale el catálogo. Un tenant de quoting tiene una sola
    (max_stores=1), así que el wizard no pide elegir — pero si llega un id explícito
    se valida contra el tenant igual, no se confía."""
    if pedido:
        row = await db.query_one(
            "SELECT id FROM stores WHERE id = %s AND tenant_id = %s", (pedido, tenant["id"])
        )
        if row is None:
            raise HTTPException(403, "esa tienda no es de tu tenant")
        return str(row["id"])
    row = await db.query_one(
        "SELECT id FROM stores WHERE tenant_id = %s AND kind = 'tienda' ORDER BY created_at LIMIT 1",
        (tenant["id"],),
    )
    if row is None:
        raise HTTPException(400, "no hay ninguna tienda con catálogo — sube tu catálogo primero")
    return str(row["id"])


@router.get("")
async def list_quotes(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    """La lista. Nunca devuelve `lines` ni `messages`: son jsonb grandes y la tabla
    solo muestra folio, cliente, total y fecha."""
    tenant = await _tenant(user, tenant_id)
    return await db.query(
        "SELECT id, number, client_name, client_company, total, status, created_at,"
        "       credit_charged_at IS NOT NULL AS charged"
        "  FROM quotes WHERE tenant_id = %s ORDER BY created_at DESC LIMIT 500",
        (tenant["id"],),
    )


@router.get("/settings")
async def get_settings(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    """Membrete + defaults, para precargar el formulario de /quotes/settings."""
    tenant = await _tenant(user, tenant_id)
    return {
        "quote_from": tenant["quote_from"],
        "quote_tax_rate": float(tenant["quote_tax_rate"] or 0),
        "quote_terms": tenant["quote_terms"],
    }


@router.put("/settings")
async def update_settings(
    body: SettingsIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    """Membrete, tasa de sales tax default y términos default. Va ANTES de
    /{quote_id} en el archivo: FastAPI matchea en orden de declaración y "settings"
    entraría como quote_id."""
    tenant = await _tenant(user, tenant_id)
    return await db.query_one(
        "UPDATE tenants SET quote_from = %s, quote_tax_rate = %s, quote_terms = %s"
        " WHERE id = %s RETURNING id, quote_from, quote_tax_rate, quote_terms",
        (body.quote_from, body.quote_tax_rate, body.quote_terms, tenant["id"]),
    )


@router.post("", status_code=201)
async def create_quote(
    body: QuoteIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    """El wizard: 3 respuestas -> el agente arma el borrador -> se cobra 1 crédito.

    El saldo se revisa DOS veces a propósito. Aquí arriba, barato, para no gastar
    tokens de Opus en un tenant que ya no tiene con qué pagar; y otra vez dentro de
    db.create_quote, en la misma transacción que el INSERT — ese es el enforcement
    real. Este chequeo previo es ahorro de costo, no la barrera."""
    tenant = await _tenant(user, tenant_id)
    if tenant["credits"] <= 0:
        raise HTTPException(402, "You're out of quote credits. Contact altavision to add more.")

    sid = await _store_id(tenant, body.store_id)
    store = await db.load_store(sid)
    if store is None or not store.catalog:
        raise HTTPException(400, "esa tienda no tiene catálogo cargado")

    intake = {"request": body.request, "budget": body.budget, "preferences": body.preferences}
    try:
        draft = await quoting_agent.draft_quote(store, intake)
    except Exception:
        # Sin el body: `request` puede traer el nombre del cliente final (PII).
        log.exception("draft_quote falló para el tenant %s", tenant["id"])
        raise HTTPException(502, "no se pudo generar la cotización, intenta de nuevo")

    tax = float(tenant["quote_tax_rate"] or 0)
    total = quotes_math.compute_totals(draft["lines"], 0, tax)["total"]
    try:
        return await db.create_quote(
            tenant["id"],
            store_id=sid,
            created_by=user["email"],
            intake=intake,
            lines=draft["lines"],
            messages=draft["messages"],
            summary=draft["summary"],
            tax_rate=tax,
            terms=draft["terms"] or tenant["quote_terms"],
            valid_until=date.today() + timedelta(days=draft["validity_days"]),
            total=total,
        )
    except db.NoCredits:
        raise HTTPException(402, "You're out of quote credits. Contact altavision to add more.")


@router.get("/{quote_id}")
async def get_quote(
    quote_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    q = dict(await _quote(quote_id, await _tenant(user, tenant_id)))
    q.pop("messages", None)  # historial del agente: es de /refine, no del browser
    # has_documents: credit_charged_at se sella al CREAR la cotización (ahí es
    # donde se gasta el dinero real), no al generar el documento — así que no sirve
    # para saber si ya existe un PDF/XLSX que descargar. El frontend necesita esta
    # señal aparte para no mostrar botones de descarga de un documento que no existe.
    row = await db.query_one("SELECT 1 FROM quote_docs WHERE quote_id = %s LIMIT 1", (quote_id,))
    q["has_documents"] = row is not None
    return q


@router.put("/{quote_id}")
async def edit_quote(
    quote_id: str, body: QuoteEdit,
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """Guarda lo que editó el vendedor. GRATIS y funciona con saldo 0.

    El total se recalcula aquí con quotes.compute_totals: el editor lo calcula en TS
    para feedback en vivo, pero el número que se guarda y se imprime es este."""
    from psycopg.types.json import Jsonb

    tenant = await _tenant(user, tenant_id)
    await _quote(quote_id, tenant)
    lineas = [l.model_dump() for l in body.lines]
    total = quotes_math.compute_totals(lineas, body.discount_pct, body.tax_rate)["total"]
    return await db.query_one(
        "UPDATE quotes SET lines = %s, client_name = %s, client_company = %s,"
        " client_email = %s, client_phone = %s, discount_pct = %s, tax_rate = %s,"
        " valid_until = %s, terms = %s, summary = %s, total = %s, updated_at = now()"
        " WHERE id = %s AND tenant_id = %s"
        " RETURNING id, number, total, updated_at",
        (Jsonb(lineas), body.client_name, body.client_company, body.client_email,
         body.client_phone, body.discount_pct, body.tax_rate, body.valid_until,
         body.terms, body.summary, total, quote_id, tenant["id"]),
    )


@router.post("/{quote_id}/refine")
async def refine(
    quote_id: str, body: RefineIn,
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """El chat de corrección. GRATIS: la cotización ya pagó su crédito."""
    from psycopg.types.json import Jsonb

    tenant = await _tenant(user, tenant_id)
    q = await _quote(quote_id, tenant)
    store = await db.load_store(q["store_id"]) if q["store_id"] else None
    if store is None:
        raise HTTPException(400, "la tienda de esta cotización ya no existe")

    try:
        draft = await quoting_agent.refine_quote(store, q["messages"], body.instruction, q["lines"])
    except Exception:
        log.exception("refine_quote falló para la cotización %s", quote_id)
        raise HTTPException(502, "no se pudo aplicar el cambio, intenta de nuevo")

    total = quotes_math.compute_totals(
        draft["lines"], float(q["discount_pct"] or 0), float(q["tax_rate"] or 0)
    )["total"]
    return await db.query_one(
        "UPDATE quotes SET lines = %s, messages = %s, summary = %s, total = %s,"
        " updated_at = now() WHERE id = %s AND tenant_id = %s"
        " RETURNING id, number, lines, summary, total, updated_at",
        (Jsonb(draft["lines"]), Jsonb(draft["messages"]), draft["summary"], total,
         quote_id, tenant["id"]),
    )


FMT_CONTENT_TYPE = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


@router.post("/{quote_id}/documents")
async def generate_documents(
    quote_id: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    """(Re)genera PDF + XLSX. Cobra 1 crédito SOLO si esta cotización nunca cobró
    (db.charge_quote está guardado por credit_charged_at) — regenerar tras corregir
    en el editor es gratis, incluso con saldo 0."""
    from psycopg.types.json import Jsonb

    tenant = await _tenant(user, tenant_id)
    q = await _quote(quote_id, tenant)
    if not q.get("client_name"):
        raise HTTPException(400, "add the client's name before generating documents")

    try:
        await db.charge_quote(tenant["id"], quote_id)
    except db.NoCredits:
        raise HTTPException(402, "You're out of quote credits. Contact altavision to add more.")

    totals = quotes_math.compute_totals(q["lines"], float(q["discount_pct"] or 0), float(q["tax_rate"] or 0))
    urls = [l["image"] for l in q["lines"] if l.get("image")]
    images = await quoting_docs.fetch_images(urls)

    docs = {
        "pdf": quoting_docs.render_pdf(dict(q), dict(tenant), totals, images),
        "xlsx": quoting_docs.render_xlsx(dict(q), dict(tenant), totals, images),
    }
    for fmt, content in docs.items():
        await db.execute(
            "INSERT INTO quote_docs (quote_id, fmt, content) VALUES (%s, %s, %s)"
            " ON CONFLICT (quote_id, fmt) DO UPDATE SET content = EXCLUDED.content,"
            " generated_at = now()",
            (quote_id, fmt, content),
        )
    return {"quote_id": quote_id, "formats": list(docs), "sizes": {k: len(v) for k, v in docs.items()}}


@router.get("/{quote_id}/document")
async def download_document(
    quote_id: str, fmt: str = Query(pattern="^(pdf|xlsx)$"),
    user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None),
):
    """Los bytes de quote_docs. MISMA validación de tenant que el resto — un PDF con
    datos de un cliente no se sirve por una URL adivinable sin auth."""
    tenant = await _tenant(user, tenant_id)
    await _quote(quote_id, tenant)  # 404/403 antes de tocar quote_docs
    row = await db.query_one(
        "SELECT content FROM quote_docs WHERE quote_id = %s AND fmt = %s", (quote_id, fmt)
    )
    if row is None:
        raise HTTPException(404, "document not generated yet — call POST .../documents first")
    return Response(
        content=bytes(row["content"]),
        media_type=FMT_CONTENT_TYPE[fmt],
        headers={"Content-Disposition": f'attachment; filename="{quote_id}.{fmt}"'},
    )


if __name__ == "__main__":
    # Self-check offline (sin DB, sin llave): validators y orden de rutas.
    import pydantic

    QuoteIn(request="20 exterior door locks plus install")
    for malo in ({"request": ""}, {"request": "z" * 4001}, {"request": "ok"}):
        try:
            QuoteIn(**malo)
            if malo["request"] == "ok":
                raise SystemExit("QuoteIn aceptó un request de 2 chars")
        except pydantic.ValidationError:
            pass

    # El editor: el vendedor puede poner el precio que quiera, pero no basura.
    QuoteEdit(lines=[{"description": "Labor", "qty": 8, "unit_price": 95}])
    for malo in (
        {"lines": [{"description": "", "qty": 1, "unit_price": 1}]},
        {"lines": [{"description": "x", "qty": -1, "unit_price": 1}]},
        {"lines": [{"description": "x", "qty": 1, "unit_price": -5}]},
        {"tax_rate": 150},
        {"discount_pct": 101},
        {"lines": [{"description": "x", "qty": 1, "unit_price": 1}] * (MAX_LINES + 1)},
    ):
        try:
            QuoteEdit(**malo)
            raise SystemExit(f"QuoteEdit aceptó algo inválido: {list(malo)}")
        except pydantic.ValidationError:
            pass

    # /settings tiene que declararse ANTES que /{quote_id} en CADA verbo que
    # comparten (GET y PUT) o "settings" entra como quote_id y la pantalla de
    # configuración devuelve 404/lee la cotización equivocada.
    paths = [(r.path, sorted(r.methods)) for r in router.routes]
    for verbo in ("GET", "PUT"):
        orden = [p for p, m in paths if verbo in m]
        assert orden.index("/api/quotes/settings") < orden.index("/api/quotes/{quote_id}"), (verbo, orden)

    # El gate es por feature, no por nombre de plan.
    assert plans.has("quoting", "quoting") and not plans.has("pro", "quoting")

    print("quoting_routes offline OK")
