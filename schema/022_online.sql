-- 022_online.sql — asistente "En línea" (M14 de PLAN-DASHBOARD.md): producto aparte que el
-- superadmin prende por tenant. Vive en <slug>.altavision.ai (la raíz, sin token) y por
-- dentro es una fila más de `stores` con kind='online' — así reusa token, events, orders,
-- cupones, fichas y pagos sin código nuevo. Ver CLAUDE.md "En línea".

-- Producto aparte, independiente del plan. online_conv_limit: conversaciones al mes del
-- asistente en línea; al llegar, el chat se corta (a diferencia de las sucursales, que solo
-- cuentan). NULL = sin límite.
ALTER TABLE tenants ADD COLUMN online_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE tenants ADD COLUMN online_conv_limit integer CHECK (online_conv_limit > 0);
-- Con qué proveedor cobra el link de pago (pagos.py). Hoy solo NetPay.
ALTER TABLE tenants ADD COLUMN payment_provider text NOT NULL DEFAULT 'netpay'
  CHECK (payment_provider IN ('netpay'));

ALTER TABLE stores ADD COLUMN kind text NOT NULL DEFAULT 'tienda' CHECK (kind IN ('tienda', 'online'));
CREATE UNIQUE INDEX stores_one_online_idx ON stores (tenant_id) WHERE kind = 'online';

-- Configuración del en línea (en las sucursales se quedan en su default y no se usan).
-- catalog_mode: propio = su propio CSV; sucursal = el de catalog_store_id; todas = la unión
-- de las sucursales del tenant. pickup_mode: elige = el cliente escoge sucursal; fija = pickup_store_id.
ALTER TABLE stores
  ADD COLUMN catalog_mode text NOT NULL DEFAULT 'propio' CHECK (catalog_mode IN ('propio', 'sucursal', 'todas')),
  ADD COLUMN catalog_store_id uuid REFERENCES stores ON DELETE SET NULL,
  ADD COLUMN pickup_mode text NOT NULL DEFAULT 'elige' CHECK (pickup_mode IN ('elige', 'fija')),
  ADD COLUMN pickup_store_id uuid REFERENCES stores ON DELETE SET NULL,
  ADD COLUMN pickup_days_min integer NOT NULL DEFAULT 0 CHECK (pickup_days_min >= 0),
  ADD COLUMN pickup_days_max integer NOT NULL DEFAULT 1,
  ADD COLUMN shipping_enabled boolean NOT NULL DEFAULT false,
  ADD COLUMN shipping_cost numeric(12,2) NOT NULL DEFAULT 0 CHECK (shipping_cost >= 0),
  ADD COLUMN free_shipping_from numeric(12,2) CHECK (free_shipping_from > 0),  -- NULL = nunca gratis
  ADD COLUMN shipping_days_min integer NOT NULL DEFAULT 2 CHECK (shipping_days_min >= 0),
  ADD COLUMN shipping_days_max integer NOT NULL DEFAULT 5,
  ADD COLUMN shipping_coverage text,   -- "Solo Chihuahua capital": informativo, no bloquea
  ADD COLUMN contact_phone text,       -- a dónde manda el asistente lo que no resuelve
  ADD COLUMN hours text,               -- horario de atención / de recogida
  ADD COLUMN privacy_url text,         -- aviso de privacidad propio; NULL = el de altavision
  ADD CONSTRAINT stores_pickup_days_chk CHECK (pickup_days_min <= pickup_days_max),
  ADD CONSTRAINT stores_shipping_days_chk CHECK (shipping_days_min <= shipping_days_max);

-- Pedidos del en línea. fulfillment: recoger (en pickup_store_id) o envio (a `shipping`).
-- customer/shipping son datos personales (LFPDPPP): nunca salen por /public/*.
-- eta_from/eta_to: fecha estimada calculada al crear el pedido, para que no se mueva si
-- después cambia la configuración.
ALTER TABLE orders
  ADD COLUMN fulfillment text NOT NULL DEFAULT 'recoger' CHECK (fulfillment IN ('recoger', 'envio')),
  ADD COLUMN pickup_store_id uuid REFERENCES stores ON DELETE SET NULL,
  ADD COLUMN customer jsonb,
  ADD COLUMN shipping jsonb,
  ADD COLUMN shipping_cost numeric(12,2) NOT NULL DEFAULT 0,
  ADD COLUMN needs_invoice boolean NOT NULL DEFAULT false,
  ADD COLUMN eta_from date,
  ADD COLUMN eta_to date,
  ADD COLUMN carrier text,   -- paquetería, opcional al marcar Enviado
  ADD COLUMN tracking text,  -- número de guía, opcional
  ADD CONSTRAINT orders_envio_link_chk CHECK (fulfillment <> 'envio' OR payment = 'link');
