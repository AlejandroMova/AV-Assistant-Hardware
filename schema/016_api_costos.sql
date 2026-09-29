-- Costo por conversación del chat del cliente (costos.py). Solo lo lee el superadmin
-- (/superadmin/costos). Sin texto del cliente: solo tokens y conteos en `detalle`.
CREATE TABLE api_costos (
  id bigserial PRIMARY KEY,
  store_id uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  session_id text NOT NULL,
  ts timestamptz NOT NULL DEFAULT now(),
  proveedor text NOT NULL,         -- claude | serpapi | voyage
  usd numeric(12, 6) NOT NULL,
  detalle jsonb
);
CREATE INDEX api_costos_ts_idx ON api_costos (ts DESC);
