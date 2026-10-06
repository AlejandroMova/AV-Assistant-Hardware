"""Proveedores de pago con link (M14). El tenant elige uno (`tenants.payment_provider`) y todo
lo que cobra — el carrito de sucursal y el del asistente en línea — pasa por aquí en vez de
llamar a un proveedor directo.

Un proveedor es un módulo con esta interfaz (la de netpay.py, el único hoy):
- `crear_link(secret, order_id, total, tienda, regreso) -> (session_id, url)`
- `registrar_webhook(secret, url)` — también valida la llave al guardarla
- `transaccion(secret, tx_id) -> dict` y `pago_valido(tx, order_id, total) -> bool`
- `cifrar(secret) -> bytes` / `descifrar(blob) -> str`
- `Error`: la excepción que lanza cuando el proveedor falla
Su llave cifrada vive en `tenants.<nombre>_secret` (+ `<nombre>_key_hint`) y su aviso de pago
llega a su propia ruta (`/public/netpay/{tenant_id}` en orders_routes).

Agregar uno: el módulo, una entrada en PROVEEDORES, su valor en el CHECK de
`tenants.payment_provider` (migración nueva), sus columnas de llave, su ruta de aviso y su
formulario en /admin/marca.
"""
import netpay

PROVEEDORES = {"netpay": netpay}
NOMBRES = {"netpay": "NetPay"}  # lo que ve el admin en el selector


def proveedor(nombre: str):
    return PROVEEDORES[nombre]


def llave(tenant: dict) -> bytes | None:
    """La llave cifrada del proveedor elegido, de una fila de tenants que traiga
    `payment_provider` y las columnas `<nombre>_secret`. None = no puede cobrar con link."""
    return tenant.get(f"{tenant['payment_provider']}_secret")


if __name__ == "__main__":
    assert set(PROVEEDORES) == set(NOMBRES)
    for nombre, mod in PROVEEDORES.items():
        for f in ("crear_link", "registrar_webhook", "transaccion", "pago_valido", "cifrar", "descifrar", "Error"):
            assert hasattr(mod, f), f"{nombre} no tiene {f}"
    assert llave({"payment_provider": "netpay", "netpay_secret": b"x"}) == b"x"
    assert llave({"payment_provider": "netpay", "netpay_secret": None}) is None
    print("pagos offline OK")
