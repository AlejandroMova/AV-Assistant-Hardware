-- 018_coupon_per_unit.sql — cupón "por pieza" ($X por unidad) y cupones para
-- solo algunos productos. La cuenta vive en coupons_routes.descuento.

-- Sin IF EXISTS a propósito: si el nombre no es éste, que truene la migración en
-- vez de dejar viva la regla vieja (que rechazaría 'per_unit').
ALTER TABLE coupons DROP CONSTRAINT coupons_kind_check,
  ADD CONSTRAINT coupons_kind_check CHECK (kind IN ('fixed', 'percent', 'per_unit'));

-- SKUs a los que aplica el cupón, tal como están en catalog_items. NULL = todos.
ALTER TABLE coupons ADD COLUMN skus text[];
