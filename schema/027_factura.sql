-- 027_factura.sql — el cliente pide factura desde el carrito del chat (sucursal y en línea):
-- sube su constancia de situación fiscal y elige el uso de CFDI. El admin lo prende o apaga
-- para todo el tenant en Marca → «Facturas». Los datos de contacto van en orders.customer
-- (el mismo jsonb del en línea, M14) y orders.needs_invoice ya existe (022_online.sql).

-- Default false: el en línea pierde su casilla de factura hasta que el admin lo prenda.
ALTER TABLE tenants ADD COLUMN invoice_enabled boolean NOT NULL DEFAULT false;

-- El uso de CFDI tal como lo eligió (o escribió, con «Otro») el cliente, y cuándo aceptó que
-- se usara su constancia para facturar (casilla obligatoria del aviso de privacidad).
ALTER TABLE orders
  ADD COLUMN cfdi_use text,
  ADD COLUMN invoice_consent_at timestamptz;

-- La constancia: PDF o fotos. En Postgres y no en Vercel Blob, porque las URLs de Blob son
-- públicas y la constancia trae RFC, CURP y domicilio fiscal. Solo sale por
-- GET /api/orders/{id}/invoice-files/{file_id}, con sesión y del mismo tenant.
-- ponytail: no se borra nunca (orders tampoco); falta definir el plazo de conservación del aviso.
CREATE TABLE order_invoice_files (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     uuid NOT NULL REFERENCES orders ON DELETE CASCADE,
  name         text NOT NULL,
  content_type text NOT NULL CHECK (content_type IN ('application/pdf', 'image/jpeg', 'image/png')),
  content      bytea NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX order_invoice_files_order ON order_invoice_files (order_id);
