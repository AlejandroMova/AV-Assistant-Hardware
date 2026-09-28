-- Vector (embedding) de cada página de ficha, para la búsqueda híbrida (M13, ver embeddings.py).
-- float32 en bytes, 1024 dimensiones de voyage-4. NULL = todavía sin vector (sin VOYAGE_API_KEY al
-- subir, o Voyage falló): esa página solo se encuentra por palabras hasta que corra
-- `python embeddings.py`. En bytea y no pgvector: la similitud se calcula en Python sobre las
-- páginas de UNA tienda (cientos), sin depender de que el Postgres de Railway traiga la extensión.
ALTER TABLE documento_paginas ADD COLUMN embedding bytea;
