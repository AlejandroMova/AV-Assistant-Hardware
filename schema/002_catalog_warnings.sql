-- M3 — /api/stores/{id}/catalog/status devuelve los warnings del último parseo de
-- CSV (columnas sin mapear, precios no numéricos, SKUs duplicados). Se sobrescriben
-- en cada subida; '[]' = la última subida entró limpia.
ALTER TABLE stores ADD COLUMN catalog_warnings jsonb NOT NULL DEFAULT '[]';
