-- Fichas de producto: datos que el asistente investiga en internet (tipo, uso,
-- interior/exterior, rendimiento...) cuando un nombre de catálogo no dice para
-- qué sirve un producto ("SOLARTEX ACRILICO" no dice "interior"). Búsqueda
-- perezosa por sku+clave, mismo espíritu que la imagen perezosa de M3.2, pero
-- con FK a `stores` y NO a `catalog_items`: catalog_items se borra completo en
-- cada subida de CSV (db.replace_catalog hace DELETE + INSERT), y una ficha ya
-- investigada no debe perderse solo porque el retailer actualizó precios.
CREATE TABLE product_facts (
  store_id   uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  sku        text NOT NULL,
  clave      text NOT NULL,
  valor      text NOT NULL,
  fuente     text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (store_id, sku, clave)
);
