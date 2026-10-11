import { RdError } from "@/components/rd";
import type { StoreProfile } from "@/components/store-profile-actions";
import { detalle, loadTenantSettings, type TenantSettings } from "@/components/tenant-settings";
import { BrandingForm } from "./branding-form";

// M5 + rediseño 2026-10: Marca = solo apariencia (colores, logo y slogan, cómo se presenta cada
// canal). Lo demás que vivía aquí se movió a Tiendas y en línea (perfil de cada sucursal,
// pedidos desde el chat, instrucciones del superadmin) y a Pagos y facturas (NetPay, pago con
// tarjeta, factura). La reusa /superadmin/[tid]/marca: `tenantId` presente = el tenant que eligió
// el superadmin (el backend valida los dos casos) y `stores` = sus tiendas, ya traídas.
export async function MarcaView({ tenantId, stores }: { tenantId?: string; stores?: StoreProfile[] }) {
  let data: TenantSettings | null = null;
  let error = "";
  try {
    data = await loadTenantSettings(tenantId, stores);
  } catch (e) {
    error = detalle(e);
  }
  const base = tenantId ? `/superadmin/${tenantId}` : "/admin";
  const tiendasPath = tenantId ? `${base}/tiendas` : "/admin/en-linea/configuracion";

  return (
    <>
      {error && <RdError>{error}</RdError>}
      {data && <BrandingForm data={data} tenantId={tenantId} paths={[`${base}/marca`, tiendasPath]} />}
    </>
  );
}
