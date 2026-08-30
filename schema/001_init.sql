-- 001_init.sql — schema completo del dashboard multi-tenant (M0 de PLAN-DASHBOARD.md).
-- Se aplica una sola vez, en orden, desde db.migrate(). No editar un archivo ya
-- aplicado: agregar 002_*.sql, 003_*.sql, etc.

CREATE TABLE tenants (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  slug          text UNIQUE NOT NULL,               -- <slug>.altavision.ai
  plan          text NOT NULL DEFAULT 'esencial',   -- esencial | pro | escala
  status        text NOT NULL DEFAULT 'activo',     -- activo | suspendido
  last_payment_at   date,
  next_due_at       date,
  brand_logo_url    text,
  brand_accent      text DEFAULT '#2bbffe',
  brand_navbar_bg   text DEFAULT '#091147',
  brand_navbar_text text DEFAULT '#ffffff',
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE stores (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id     uuid NOT NULL REFERENCES tenants ON DELETE CASCADE,
  name          text NOT NULL,
  location      text,
  language      text NOT NULL DEFAULT 'Spanish (México)',
  qr_token      text UNIQUE NOT NULL,               -- <tenant>.altavision.ai/<token>
  store_map     text,
  catalog_source     text NOT NULL DEFAULT 'csv',   -- csv | api
  catalog_updated_at timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- El superadmin pre-autoriza un email; el sub de Auth0 se enlaza en el primer login.
CREATE TABLE users (
  email      text PRIMARY KEY,
  auth0_sub  text UNIQUE,
  role       text NOT NULL,                          -- admin | superadmin
  tenant_id  uuid REFERENCES tenants ON DELETE CASCADE,  -- NULL para superadmin
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog_items (
  store_id uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  sku text NOT NULL,
  name text, description text, category text, brand text,
  price numeric, stock integer, image text,
  PRIMARY KEY (store_id, sku)
);

CREATE TABLE events (
  id bigserial PRIMARY KEY,
  store_id uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  session_id text NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(),
  kind text NOT NULL,              -- user_message | search
  query text,
  results_count integer,
  skus jsonb
);
CREATE INDEX events_store_ts_idx ON events (store_id, ts DESC);
