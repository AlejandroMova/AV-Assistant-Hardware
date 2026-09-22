-- 007_user_stores.sql — a qué tienda(s) ve un admin/user. El idioma vive por
-- tienda (ver 001_init.sql), no por tenant; esto es lo que permite saber qué
-- idioma de template de Auth0 mandarle a cada usuario (ver auth.invite_user).
CREATE TABLE user_stores (
  user_email text NOT NULL REFERENCES users ON DELETE CASCADE,
  store_id   uuid NOT NULL REFERENCES stores ON DELETE CASCADE,
  PRIMARY KEY (user_email, store_id)
);
