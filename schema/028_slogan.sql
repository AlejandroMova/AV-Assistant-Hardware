-- 028_slogan.sql — el slogan de la tienda, en la tarjeta de bienvenida del chat (handoff 8c)
-- junto al logo. Uno por tenant, como el logo; lo editan el admin y el superadmin en Marca.
-- NULL = el chat no muestra la línea.
ALTER TABLE tenants ADD COLUMN brand_slogan text CHECK (char_length(brand_slogan) <= 80);
