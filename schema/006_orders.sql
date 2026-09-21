-- 006_orders.sql — carrito en chat.html + tablero de órdenes para empleados.
-- No editar 001-005: ya aplicados (db.migrate, db.py).

-- users.role ahora admite 'user' además de 'admin'/'superadmin' (empleado: solo
-- ve/toma/completa órdenes, sin acceso a catálogo/marca/analítica — ver
-- auth.require_admin). Sin CHECK, igual que el resto de la columna hasta hoy.

-- Folio de orden por tienda, mismo patrón que tenants.quote_seq (003_quoting.sql):
-- no se reinicia, el UNIQUE (store_id, number) de abajo es lo que lo hace seguro.
ALTER TABLE stores ADD COLUMN order_seq integer NOT NULL DEFAULT 0;

CREATE TABLE orders (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  store_id     uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  number       integer NOT NULL,                 -- #N que ve el cliente y el mostrador
  session_id   text,

  -- Snapshot de precio, igual que quotes.lines (003_quoting.sql) y por la misma
  -- razón: el catálogo puede cambiar después, y la orden ya cobrada/entregada no
  -- debe moverse. [{sku, name, price, qty}], armado server-side desde el catálogo.
  lines        jsonb NOT NULL DEFAULT '[]',
  total        numeric(12,2) NOT NULL,

  status       text NOT NULL DEFAULT 'pending',  -- pending | taken | completed
  taken_by     text REFERENCES users(email) ON DELETE SET NULL,
  taken_at     timestamptz,
  completed_at timestamptz,

  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (store_id, number)
);
CREATE INDEX orders_store_created_idx ON orders (store_id, created_at DESC);
