-- 026_operadores.sql — varias personas en un mismo correo (tiendas con una sola cuenta).
-- La lista de nombres es por correo; quién está usando la cuenta lo guarda cada dispositivo
-- (cookie `operador` del dashboard), no la DB: dos tablets con el mismo correo no chocan.
-- Se agregan desde el sidebar (POST /api/me/operadores); el admin renombra/borra en Equipo.
ALTER TABLE users ADD COLUMN operadores text[] NOT NULL DEFAULT '{}';

-- Quién tomó la orden, además del correo. taken_by (correo) sigue siendo el permiso para
-- completar; NULL = se tomó sin nombre elegido (o antes de esto).
ALTER TABLE orders ADD COLUMN taken_by_name text;
