-- 024_user_all_stores.sql — usuarios que ven TODAS las tiendas del tenant, incluidas las
-- que se creen después: el trigger los agrega a user_stores al insertar la tienda
-- (cubre sucursal, en línea y cualquier otro INSERT sin tocar cada ruta).
ALTER TABLE users ADD COLUMN all_stores boolean NOT NULL DEFAULT false;

CREATE FUNCTION grant_new_store_to_all_stores_users() RETURNS trigger AS $$
BEGIN
  INSERT INTO user_stores (user_email, store_id)
  SELECT u.email, NEW.id FROM users u
  WHERE u.tenant_id = NEW.tenant_id AND u.all_stores
  ON CONFLICT DO NOTHING;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER stores_grant_all_stores_users AFTER INSERT ON stores
  FOR EACH ROW EXECUTE FUNCTION grant_new_store_to_all_stores_users();
