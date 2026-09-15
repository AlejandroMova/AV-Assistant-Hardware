-- Assets finales por sucursal: el cartel (y el QR ya compuesto) que Claude Design
-- entrega tras el paso manual de M4. El superadmin los sube una vez listos; el
-- admin de esa tienda solo los ve y descarga para imprimir.
ALTER TABLE stores
  ADD COLUMN qr_asset_url      text,
  ADD COLUMN poster_asset_url  text,
  ADD COLUMN assets_updated_at timestamptz;
