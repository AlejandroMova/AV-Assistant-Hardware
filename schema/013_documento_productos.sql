-- Nombres de producto que escribe cada ficha (M13, ver documentos_routes.productos_de_ficha):
-- palabras que la ficha escribe en MAYÚSCULAS dentro de oraciones normales ("aplique SELLOTEX
-- GRIS…"). Junto con las palabras distintivas del catálogo de la tienda, sirven para saber qué
-- producto nombró el cliente y avisarle al agente si lo cambia en su búsqueda (Sellotex -> Selloflex).
-- NULL = todavía sin calcular (fichas subidas antes de esta migración): `python embeddings.py`.
ALTER TABLE documentos ADD COLUMN productos text[];
