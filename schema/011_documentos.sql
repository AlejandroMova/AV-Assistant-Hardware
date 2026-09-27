-- Fichas técnicas en PDF (M13). Biblioteca global que sube el superadmin, y por
-- tienda cuáles aplican. Una página = un chunk: el texto que el superadmin
-- verificó al subir es lo que lee el modelo y contra lo que se validan las
-- citas de agent.mandar_a_vendedor_con_ficha.
CREATE TABLE documentos (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  marca      text NOT NULL,            -- empresa: Retex, Comex... (varios docs por marca)
  titulo     text NOT NULL,
  -- El PDF original: el cliente lo abre en la página citada (GET /public/documentos/{id}.pdf).
  -- En la DB y no en Vercel Blob: son ~200 KB cada uno, y así se prueba igual en local.
  pdf        bytea NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- `busqueda` se arma al insertar (db.guardar_documento) con el texto ya sin
-- acentos (agent._fold) -- así la búsqueda no necesita la extensión unaccent.
CREATE TABLE documento_paginas (
  documento_id uuid NOT NULL REFERENCES documentos ON DELETE CASCADE,
  pagina       integer NOT NULL,
  texto        text NOT NULL,
  busqueda     tsvector NOT NULL,
  PRIMARY KEY (documento_id, pagina)
);
CREATE INDEX documento_paginas_busqueda_idx ON documento_paginas USING GIN (busqueda);

CREATE TABLE store_documentos (
  store_id     uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  documento_id uuid NOT NULL REFERENCES documentos ON DELETE CASCADE,
  PRIMARY KEY (store_id, documento_id)
);
