-- 030_catalog_photos.sql — fotos de producto corregidas a mano (Catálogo → «Fotos», admin y
-- superadmin). Por tenant + sku: vale para todas sus sucursales y el en línea (decisión del
-- usuario), y no se pierde al subir el CSV (catalog_items se borra en cada subida; mismo
-- motivo que product_facts). Gana sobre la imagen del CSV y la de la búsqueda perezosa.
-- image NULL = «Quitar foto»: sin foto y show_product_card no la vuelve a buscar.
CREATE TABLE catalog_photos (
  tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  sku text NOT NULL,
  image text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, sku)
);
