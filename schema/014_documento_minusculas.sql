-- Palabras que cada ficha usa en minúsculas (M13, ver documentos_routes.minusculas_de_ficha): son
-- palabras normales ("agua", "piso", "muro"). Sirven para que el catálogo de la tienda marque como
-- nombre de producto solo lo que no es palabra normal (SELLOTEX, SHIELD) -- ver
-- agent._vocabulario_de_productos. NULL = sin calcular: `python embeddings.py`.
ALTER TABLE documentos ADD COLUMN minusculas text[];
