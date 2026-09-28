-- Todas las palabras de cada ficha, sin acentos (M13, documentos_routes.palabras_de_ficha). Una palabra
-- del catálogo solo cuenta como nombre de producto si además sale en alguna ficha: en producción
-- «casa» (de un nombre del catálogo, pero en ninguna ficha) hizo saltar el aviso de producto.
-- NULL = sin calcular: `python embeddings.py`.
ALTER TABLE documentos ADD COLUMN palabras text[];
