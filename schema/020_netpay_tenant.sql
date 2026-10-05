-- 020_netpay_tenant.sql — la llave de NetPay pasa de la sucursal al tenant.
-- Una cadena cobra con UNA cuenta NetPay (un RFC) en todas sus sucursales, y NetPay
-- guarda una sola URL de aviso por llave: con la llave por sucursal, la segunda
-- sucursal pisaba el aviso de la primera y sus pagos nunca se marcaban pagados.
-- Las columnas de 019 nunca llegaron a producción: se quitan sin migrar datos.
ALTER TABLE stores DROP COLUMN netpay_secret, DROP COLUMN netpay_key_hint;

-- Cifrada con Fernet (netpay.cifrar, env NETPAY_KEY_SECRET). NULL = sin NetPay.
ALTER TABLE tenants ADD COLUMN netpay_secret bytea;
ALTER TABLE tenants ADD COLUMN netpay_key_hint text;  -- últimos 4: lo único que ve el dashboard
