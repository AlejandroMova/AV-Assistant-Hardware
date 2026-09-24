-- Ajustes del asistente por tienda que solo edita el superadmin
-- (PUT /api/admin/stores/{sid}/assistant):
-- special_request: instrucciones propias de esta tienda que van al final del
--   system prompt, en su propio bloque de caché (ver agent.build_special_request).
-- welcome_subtitle: el subtítulo de bienvenida del chat. NULL = el texto por
--   default de chat.html (p. ej. para tiendas donde todo se pide en mostrador).
ALTER TABLE stores ADD COLUMN special_request text;
ALTER TABLE stores ADD COLUMN welcome_subtitle text;
