-- 019_netpay.sql — pagar con link de NetPay desde el carrito (netpay.py, orders_routes.py).

-- Llave secreta de NetPay de la tienda (la cuenta es de la ferretería), cifrada con
-- Fernet (netpay.cifrar, env NETPAY_KEY_SECRET). NULL = sin NetPay: el chat solo ofrece
-- pagar en mostrador. `netpay_key_hint` = últimos 4 caracteres, lo único que ve el dashboard.
ALTER TABLE stores ADD COLUMN netpay_secret bytea;
ALTER TABLE stores ADD COLUMN netpay_key_hint text;

-- 'mostrador' = se cobra al recoger (lo de siempre); 'link' = se paga en NetPay y
-- paid_at lo pone el webhook ya confirmado. Una orden 'link' sin paid_at no sale en el
-- tablero (GET /api/orders).
ALTER TABLE orders ADD COLUMN payment text NOT NULL DEFAULT 'mostrador'
  CHECK (payment IN ('mostrador', 'link'));
ALTER TABLE orders ADD COLUMN paid_at timestamptz;
ALTER TABLE orders ADD COLUMN netpay_session_id text;
ALTER TABLE orders ADD COLUMN netpay_transaction_id text;
CREATE INDEX orders_netpay_session_idx ON orders (netpay_session_id) WHERE netpay_session_id IS NOT NULL;
-- Un pago de NetPay paga UNA orden: sin esto, un webhook falso podría reusar la
-- transacción real de otra orden del mismo monto.
CREATE UNIQUE INDEX orders_netpay_tx_idx ON orders (netpay_transaction_id) WHERE netpay_transaction_id IS NOT NULL;
