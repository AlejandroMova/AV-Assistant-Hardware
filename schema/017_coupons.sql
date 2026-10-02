-- 017_coupons.sql — cupones de descuento por tienda (los crea el admin en
-- /admin/cupones, los escribe el cliente en chat.html). coupons_routes.py.

CREATE TABLE coupons (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  store_id    uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  code        text NOT NULL,                    -- lo que escribe el cliente
  description text NOT NULL DEFAULT '',         -- para quién es (solo lo ve el admin)
  kind        text NOT NULL CHECK (kind IN ('fixed', 'percent')),
  value       numeric(12,2) NOT NULL CHECK (value > 0),
  -- Límites opcionales: NULL = sin límite.
  min_total   numeric(12,2),
  expires_at  date,                             -- vale hasta ese día inclusive
  max_uses    integer CHECK (max_uses > 0),
  uses        integer NOT NULL DEFAULT 0,       -- órdenes creadas con el cupón
  active      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (kind <> 'percent' OR value <= 100)
);
-- Sin distinguir mayúsculas: "verano10" y "VERANO10" son el mismo cupón.
CREATE UNIQUE INDEX coupons_store_code_idx ON coupons (store_id, upper(code));

-- `total` sigue siendo lo que se cobra (ya con descuento); el subtotal es total + discount.
ALTER TABLE orders ADD COLUMN coupon_code text;
ALTER TABLE orders ADD COLUMN discount numeric(12,2) NOT NULL DEFAULT 0;
