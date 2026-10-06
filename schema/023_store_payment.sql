-- 023_store_payment.sql — el pago con tarjeta se prende/apaga y elige proveedor por fila de
-- stores (cada sucursal y el en línea), en Marca → «Pagos con tarjeta». La llave sigue
-- siendo una por tenant (tenants.netpay_secret): una cuenta NetPay para todas.

-- Default true: al aplicar esta migración nadie pierde el botón «Pagar con tarjeta».
ALTER TABLE stores ADD COLUMN payment_link boolean NOT NULL DEFAULT true;
-- Con qué proveedor cobra esa fila (pagos.py). Hoy solo NetPay.
ALTER TABLE stores ADD COLUMN payment_provider text NOT NULL DEFAULT 'netpay'
  CHECK (payment_provider IN ('netpay'));

-- Lo reemplaza el de cada fila de stores (el del en línea es el de su fila kind='online').
ALTER TABLE tenants DROP COLUMN payment_provider;
