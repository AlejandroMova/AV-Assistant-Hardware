-- El instructivo/ficha técnica por producto (columna del CSV o generado por
-- agent.BRAND_URL_TEMPLATES). Mismo trato que `image`: opcional, NULL si no hay.
ALTER TABLE catalog_items ADD COLUMN manual_url text;
