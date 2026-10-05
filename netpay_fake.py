"""NetPay falso SOLO para desarrollo local (nunca se despliega): imita las 3 llamadas que
usa netpay.py y una «página de pago» con Aprobar / Rechazar que manda el aviso al webhook,
igual que NetPay. Sirve para probar el flujo completo sin cuenta, túnel ni tarjetas.

    ../venv/bin/uvicorn netpay_fake:app --port 8001
    # en .env del backend:
    NETPAY_API_URL=http://localhost:8001
    API_PUBLIC_URL=http://localhost:8000

Cualquier llave que empiece con sk_ sirve; otra = 401 (para probar «NetPay rechazó la llave»).
Responde como la doc actual («Netpay Checkout Hosted»): link en `hostedCheckoutUrl`, `linkType`
NETPAY_CHECKOUT obligatorio, y el espacio de la dirección de aviso se consulta (GET), se crea
(POST, error si ya hay una) o se reemplaza (PUT).
Todo en memoria: reiniciarlo olvida links y webhooks (hay que volver a guardar la llave).
"""
import time
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

app = FastAPI()
WEBHOOKS: dict[str, str] = {}    # llave -> url del webhook
SESIONES: dict[str, dict] = {}   # sessionId -> {llave, body}
TRANSACCIONES: dict[str, dict] = {}


def _llave(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("sk_"):
        raise HTTPException(401, "invalid key")
    return authorization


@app.get("/v3/webhooks/")
async def ver_webhook(authorization: str | None = Header(None)):
    url = WEBHOOKS.get(_llave(authorization))
    if url is None:
        raise HTTPException(404, "webhook not found")
    return {"id": 1, "webhook": url}


@app.post("/v3/webhooks/")
async def crear_webhook(body: dict, authorization: str | None = Header(None)):
    llave = _llave(authorization)
    if llave in WEBHOOKS:
        raise HTTPException(400, "webhook already exists")
    WEBHOOKS[llave] = body["webhook"]
    return {"id": 1, "webhook": body["webhook"]}


@app.put("/v3/webhooks/")
async def cambiar_webhook(body: dict, authorization: str | None = Header(None)):
    llave = _llave(authorization)
    if llave not in WEBHOOKS:
        raise HTTPException(404, "webhook not found")
    WEBHOOKS[llave] = body["webhook"]
    return {"id": 1, "webhook": body["webhook"]}


@app.post("/v3.2/checkout/session/")
async def sesion(body: dict, request: Request, authorization: str | None = Header(None)):
    llave = _llave(authorization)
    if body.get("linkType") != "NETPAY_CHECKOUT":
        raise HTTPException(400, "linkType must be NETPAY_CHECKOUT")
    sid = uuid.uuid4().hex[:24]
    SESIONES[sid] = {"llave": llave, "body": body}
    return {"id": len(SESIONES), "sessionId": sid, "linkType": "NETPAY_CHECKOUT",
            "hostedCheckoutUrl": f"{request.base_url}pagar/{sid}", "paidOut": False}


@app.get("/v3/transactions/{tx_id}")
async def transaccion(tx_id: str, authorization: str | None = Header(None)):
    tx = TRANSACCIONES.get(tx_id)
    if tx is None or tx["llave"] != _llave(authorization):
        raise HTTPException(404, "not found")
    return {k: v for k, v in tx.items() if k != "llave"}


@app.get("/pagar/{sid}", response_class=HTMLResponse)
async def pagina(sid: str):
    s = SESIONES.get(sid)
    if s is None:
        raise HTTPException(404)
    item = s["body"]["lineItems"][0]
    return f"""<!doctype html><meta name=viewport content="width=device-width">
<body style="font-family:sans-serif;max-width:420px;margin:40px auto;padding:0 16px">
<h2>NetPay FALSO (desarrollo)</h2><p>{item['name']}<br><b>${item['amount']:,.2f} MXN</b></p>
<form method=post action="/pagar/{sid}/aprobar"><button style="width:100%;height:48px">Aprobar</button></form><br>
<form method=post action="/pagar/{sid}/rechazar"><button style="width:100%;height:48px">Rechazar</button></form>
<p><a href="{s['body']['cancelUrl']}">Cancelar y regresar</a></p></body>"""


@app.post("/pagar/{sid}/{resultado}")
async def pagar(sid: str, resultado: str):
    s = SESIONES.get(sid)
    if s is None or resultado not in ("aprobar", "rechazar"):
        raise HTTPException(404)
    ok = resultado == "aprobar"
    tx_id = str(uuid.uuid4())
    TRANSACCIONES[tx_id] = {
        "llave": s["llave"], "transactionTokenId": tx_id, "status": "DONE" if ok else "REJECTED",
        "merchantReferenceCode": s["body"]["merchantRefCode"], "amount": s["body"]["lineItems"][0]["amount"],
    }
    url = WEBHOOKS.get(s["llave"])
    if url:
        aviso = {"event": "sessionLink.paid" if ok else "sessionLink.failed", "type": None,
                 "createdAt": int(time.time() * 1000),
                 "data": {"sessionId": sid, "transactionId": tx_id, "status": "DONE" if ok else "INSECURE",
                          "amount": str(TRANSACCIONES[tx_id]["amount"])}}
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(url, json=aviso)
    return RedirectResponse(s["body"]["successUrl" if ok else "cancelUrl"], status_code=303)
