"""NetPay: el único módulo que habla con su API (links de pago del carrito).

Llamadas de salida, todas con la llave secreta del TENANT en `Authorization` (la cuenta
NetPay es del cliente, no nuestra). Formato de la doc actual, «Netpay Checkout Hosted»
(docs.netpay.com.mx/v1.2.1):
- `registrar_webhook` al guardar la llave (branding_routes.set_netpay): NetPay avisa a
  POST /public/netpay/{tenant_id} cuando alguien paga. Sirve también para validar la llave.
- `crear_link` cuando el cliente toca «Pagar ahora con tarjeta» (orders_routes).
- `transaccion` al llegar el aviso: el webhook de NetPay NO viene firmado, así que no se le
  cree — se pregunta a NetPay por la transacción y `pago_valido` decide. Es lo mismo que hace
  su ejemplo oficial (docs.netpay.com.mx, «Creación de webhook»).

La llave se guarda cifrada (Fernet, env NETPAY_KEY_SECRET) y nunca sale del backend.
Sandbox por default; producción: NETPAY_API_URL=https://suite.netpay.com.mx/gateway-ecommerce
"""
import os

import httpx
from cryptography.fernet import Fernet

API_URL = os.getenv("NETPAY_API_URL", "https://gateway-154.netpaydev.com/gateway-ecommerce").rstrip("/")
TIMEOUT = 15.0



class NetPayError(Exception):
    """NetPay respondió con error o no respondió. El mensaje no trae la llave. `status` =
    el código HTTP de NetPay (None si no respondió)."""

    def __init__(self, mensaje: str, status: int | None = None):
        super().__init__(mensaje)
        self.status = status


Error = NetPayError  # nombre común de la interfaz de proveedores (pagos.py)


def _fernet() -> Fernet:
    llave = os.getenv("NETPAY_KEY_SECRET")
    if not llave:
        # Sin respaldo al azar (como UPLOAD_TICKET_SECRET): una llave perdida en un restart
        # dejaría todas las llaves guardadas sin poderse leer.
        raise RuntimeError("Falta la variable NETPAY_KEY_SECRET en el backend")
    return Fernet(llave)


def cifrar(secret: str) -> bytes:
    return _fernet().encrypt(secret.encode())


def descifrar(blob: bytes) -> str:
    return _fernet().decrypt(bytes(blob)).decode()


async def _llamar(metodo: str, ruta: str, secret: str, body: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as c:
            r = await c.request(metodo, f"{API_URL}{ruta}", json=body,
                                headers={"Authorization": secret, "Content-Type": "application/json"})
    except httpx.HTTPError as e:
        raise NetPayError(f"NetPay no respondió: {type(e).__name__}") from None
    if r.status_code >= 400:
        raise NetPayError(f"NetPay {r.status_code}: {r.text[:300]}", r.status_code)
    if not r.content:
        return {}
    try:
        return r.json()
    except ValueError:
        raise NetPayError(f"NetPay respondió algo que no es JSON: {r.text[:300]}", r.status_code) from None


def cuerpo_link(order_id: str, total: float, tienda: str, regreso: str) -> dict:
    """Un solo renglón por el total YA con cupón: NetPay no tiene renglón de descuento, y así
    lo cobrado es siempre lo que dice la orden. merchantRefCode = id de la orden: es lo que
    `pago_valido` compara. Sin `billing`: el chat es anónimo (no pedimos datos personales,
    LFPDPPP) y, sin ese objeto, la página de NetPay le pide sus datos al cliente."""
    return {
        "successUrl": regreso,
        "cancelUrl": regreso + "&cancelado=1",  # chat.html: "no se completó el pago"
        "paymentMethodTypes": ["card"],
        "merchantRefCode": order_id,
        "lineItems": [{"name": f"Compra en {tienda}"[:100], "amount": round(total, 2),
                       "quantity": 1, "currency": "MXN"}],
        "linkType": "NETPAY_CHECKOUT",  # la doc: "siempre NETPAY_CHECKOUT"
    }


async def crear_link(secret: str, order_id: str, total: float, tienda: str, regreso: str) -> tuple[str, str]:
    """-> (sessionId, link de pago). La doc actual lo regresa en `hostedCheckoutUrl`; la
    vieja («Payment Link») en `shortUrl`, que queda de respaldo."""
    r = await _llamar("POST", "/v3.2/checkout/session/", secret, cuerpo_link(order_id, total, tienda, regreso))
    link = r.get("hostedCheckoutUrl") or r.get("shortUrl")
    if not r.get("sessionId") or not link:
        raise NetPayError("NetPay no regresó el link de pago")
    return r["sessionId"], link


async def registrar_webhook(secret: str, url: str) -> None:
    """Cada llave tiene UN espacio para la dirección de aviso. Igual que el plugin oficial
    de NetPay para WooCommerce (class-netpay-page-settings.php): se consulta, y si ya hay
    una dirección se reemplaza (PUT); si no, se crea (POST). Con solo POST, guardar la llave
    por segunda vez podía rechazarse. Un 404 al consultar = espacio vacío."""
    try:
        actual = await _llamar("GET", "/v3/webhooks/", secret)
    except NetPayError as e:
        if e.status != 404:
            raise
        actual = {}
    metodo = "PUT" if isinstance(actual, dict) and actual.get("id") else "POST"
    await _llamar(metodo, "/v3/webhooks/", secret, {"webhook": url})


async def transaccion(secret: str, transaction_id: str) -> dict:
    return await _llamar("GET", f"/v3/transactions/{transaction_id}", secret)


def pago_valido(tx: dict, order_id: str, total: float) -> bool:
    """La transacción que regresa NetPay (no la del webhook) paga ESTA orden: aprobada,
    por el monto de la orden, y con nuestra referencia. Que la misma transacción no pague
    dos órdenes lo cuida el UNIQUE de orders.netpay_transaction_id (019_netpay.sql)."""
    try:
        monto = float(tx.get("amount"))
    except (TypeError, ValueError):
        return False
    return (tx.get("status") == "DONE"
            and abs(monto - float(total)) < 0.01
            and tx.get("merchantReferenceCode") == order_id)


if __name__ == "__main__":
    # Self-check offline (sin red ni DB).
    os.environ["NETPAY_KEY_SECRET"] = Fernet.generate_key().decode()
    blob = cifrar("sk_netpay_prueba")
    assert b"sk_netpay" not in blob and descifrar(blob) == "sk_netpay_prueba"

    b = cuerpo_link("ord-1", 1105.5, "Ferretería X", "https://chat/abc?orden=ord-1")
    assert b["merchantRefCode"] == "ord-1" and b["lineItems"][0]["amount"] == 1105.5
    assert b["linkType"] == "NETPAY_CHECKOUT"
    assert not {"customerName", "customerEmail", "billing"} & set(b), "datos del cliente: los pide NetPay"
    assert b["successUrl"] == "https://chat/abc?orden=ord-1"
    assert b["cancelUrl"] == "https://chat/abc?orden=ord-1&cancelado=1"

    ok = {"status": "DONE", "amount": 1105.5, "merchantReferenceCode": "ord-1"}
    assert pago_valido(ok, "ord-1", 1105.5)
    assert pago_valido({**ok, "amount": "1105.50"}, "ord-1", 1105.5)
    for malo in ({**ok, "status": "REJECTED"}, {**ok, "amount": 1.0}, {**ok, "amount": None},
                 {**ok, "merchantReferenceCode": "ord-2"}, {**ok, "merchantReferenceCode": None}):
        assert not pago_valido(malo, "ord-1", 1105.5), malo
    print("netpay offline OK")
