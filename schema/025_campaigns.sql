-- 025_campaigns.sql — campañas del asistente en línea (M15 de PLAN-DASHBOARD.md):
-- <slug>.altavision.ai/<campaña> abre el chat del en línea con su propio color, banner y
-- cupón ya puesto, manda solo `message` al agente y le dice la oferta (`offer`) en el
-- system prompt. campaigns_routes.py.

CREATE TABLE campaigns (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  store_id    uuid NOT NULL REFERENCES stores ON DELETE CASCADE,  -- la fila kind='online'
  -- Lo que va después de la diagonal. Nunca con forma de token de QR ([a-z2-7]{8}): esos
  -- los reescribe next.config a la sucursal.
  slug        text NOT NULL CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND slug !~ '^[a-z2-7]{8}$'),
  name        text NOT NULL,
  message     text NOT NULL,     -- se manda solo al abrir el link, como si lo escribiera el cliente
  offer       text NOT NULL,     -- la oferta en palabras de la tienda, para el agente
  title       text,              -- personalización del chat; NULL = lo de la marca
  subtitle    text,
  image_url   text,
  accent      text CHECK (accent ~ '^#[0-9a-fA-F]{6}$'),
  coupon_id   uuid REFERENCES coupons ON DELETE SET NULL,  -- se crea con la campaña
  expires_at  date,              -- vale hasta ese día inclusive, en la hora de la tienda
  active      boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX campaigns_store_slug_idx ON campaigns (store_id, slug);
