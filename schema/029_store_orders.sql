-- 029_store_orders.sql — carrito y pedidos desde el chat, prendido/apagado por sucursal
-- (Marca → «Pedidos desde el chat», admin y superadmin). Apagado: el asistente solo responde
-- preguntas, sin «Agregar», carrito ni cupón. El en línea ignora la columna: siempre vende
-- (db._STORE_COLS). Default true: al aplicarla nadie pierde el carrito.
ALTER TABLE stores ADD COLUMN orders_enabled boolean NOT NULL DEFAULT true;
