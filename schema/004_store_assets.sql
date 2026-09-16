-- Assets finales por sucursal: cartel(es) y QR ya compuesto, que Claude Design
-- entrega tras el paso manual de M4. Varios por tienda A PROPÓSITO (tamaños,
-- idiomas, entrada/pasillo distintos) — por eso es una tabla y no una columna en
-- `stores`. El superadmin sube y opcionalmente etiqueta cada uno; el admin de esa
-- tienda solo los ve y descarga para imprimir.
CREATE TABLE store_assets (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  store_id   uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  kind       text NOT NULL,        -- qr | poster
  label      text,                 -- opcional: "Tabloide", "Entrada norte", etc.
  url        text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX store_assets_store_idx ON store_assets (store_id, kind, created_at DESC);
