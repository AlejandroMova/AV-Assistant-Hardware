-- 003_quoting.sql — producto de cotizaciones (plan `quoting`). Mercado US, USD.
-- No editar 001/002: ya aplicados (db.migrate, db.py:144-168).

-- Descripción del negocio. NO es solo de quoting: la consumen los DOS agentes
-- (ver build_system_store en agent.py). Vive junto a store_map porque viaja
-- gratis por load_store_by_token hasta el prompt.
ALTER TABLE stores ADD COLUMN description text;

ALTER TABLE tenants
  ADD COLUMN credits             integer NOT NULL DEFAULT 0,
  ADD COLUMN monthly_credits     integer,          -- NULL = sin recarga mensual (cuenta demo)
  ADD COLUMN credits_refilled_on date,             -- mes de la última recarga (idempotencia)
  ADD COLUMN quote_seq           integer NOT NULL DEFAULT 0,        -- folio consecutivo por tenant
  ADD COLUMN quote_from          text,             -- membrete: razón social, dirección, tel, web
  ADD COLUMN quote_tax_rate      numeric(5,3) NOT NULL DEFAULT 0,   -- % US sales tax por default
  ADD COLUMN quote_terms         text;

CREATE TABLE quotes (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id    uuid NOT NULL REFERENCES tenants ON DELETE CASCADE,
  store_id     uuid REFERENCES stores ON DELETE SET NULL,   -- catálogo de origen
  number       text NOT NULL,                     -- Q-2026-0007
  status       text NOT NULL DEFAULT 'draft',     -- draft | sent

  -- PII de un TERCERO (el cliente del retailer), capturada por el staff.
  -- Aviso de privacidad propio en inglés en la UI; NO se loggea; NO se purga
  -- (una cotización es un registro comercial, no telemetría — ver retention.py).
  client_name    text,
  client_company text,
  client_email   text,
  client_phone   text,

  intake       jsonb NOT NULL DEFAULT '{}',       -- las 3 respuestas del wizard
  summary      text,                              -- lo que el agente explicó
  messages     jsonb NOT NULL DEFAULT '[]',       -- historial del agente, para /refine

  -- Líneas en jsonb y NO en tabla hija: db.replace_catalog (db.py:109) hace
  -- DELETE+INSERT de catalog_items en cada subida de CSV, así que una FK dejaría
  -- cotizaciones viejas rotas o bloquearía la subida. Una cotización es un
  -- SNAPSHOT de precio. Forma de cada línea: quoting_agent.build_lines.
  lines        jsonb NOT NULL DEFAULT '[]',

  discount_pct numeric(5,2) NOT NULL DEFAULT 0,   -- descuento global
  tax_rate     numeric(5,3) NOT NULL DEFAULT 0,   -- US sales tax, NO IVA
  valid_until  date,
  terms        text,
  total        numeric(12,2) NOT NULL DEFAULT 0,  -- calculado server-side, para la lista

  credit_charged_at timestamptz,                  -- NULL = aún no consumió crédito
  created_by   text REFERENCES users(email) ON DELETE SET NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, number)
);
CREATE INDEX quotes_tenant_created_idx ON quotes (tenant_id, created_at DESC);

-- Documentos generados. Tabla aparte para que `quotes` quede angosta: un PDF con
-- imágenes son cientos de KB y no se quiere arrastrar en cada SELECT de la lista.
CREATE TABLE quote_docs (
  quote_id     uuid NOT NULL REFERENCES quotes ON DELETE CASCADE,
  fmt          text NOT NULL,                     -- pdf | xlsx
  content      bytea NOT NULL,
  generated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (quote_id, fmt)
);
