-- 031_prototipo_americas.sql — pedidos sin precio que confirma un vendedor por teléfono.
-- tenants.sin_precios: interruptor por cliente, solo superadmin. Apagado, nada cambia.
-- payment='acordar': pedido en línea de ese cliente; el precio y el pago los acuerda el vendedor
-- por teléfono. En estos pedidos, status 'taken' = confirmado.
-- status='cancelled': lo marca el vendedor, con motivo (Analítica).
ALTER TABLE tenants ADD COLUMN sin_precios boolean NOT NULL DEFAULT false;

ALTER TABLE orders DROP CONSTRAINT orders_payment_check;
ALTER TABLE orders ADD CONSTRAINT orders_payment_check CHECK (payment IN ('mostrador', 'link', 'acordar'));
ALTER TABLE orders DROP CONSTRAINT orders_envio_link_chk;
ALTER TABLE orders ADD CONSTRAINT orders_envio_link_chk CHECK (fulfillment <> 'envio' OR payment IN ('link', 'acordar'));

ALTER TABLE orders
  ADD COLUMN followup_at timestamptz,
  ADD COLUMN followup_by text,
  ADD COLUMN cancelled_at timestamptz,
  ADD COLUMN cancelled_by text,
  ADD COLUMN cancel_reason text;
