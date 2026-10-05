-- 021_store_timezone.sql — zona horaria de cada tienda (IANA, p. ej. America/Chihuahua).
-- `events.ts` y `orders.created_at` se guardan en UTC: la analítica (horas pico, días,
-- rango de fechas) y el vencimiento de cupones las pasan a la hora de la tienda.
-- La editan admin y superadmin en el perfil de la tienda (PUT /api/stores/{id}/profile).
ALTER TABLE stores ADD COLUMN timezone text NOT NULL DEFAULT 'America/Mexico_City';
