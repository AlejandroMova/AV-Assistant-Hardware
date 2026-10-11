import Link from "next/link";
import { RdError } from "@/components/rd";
import type { StoreProfile } from "@/components/store-profile-actions";
import { detalle, loadTenantSettings, type TenantSettings } from "@/components/tenant-settings";
import { TiendasTabs } from "./tiendas";

// Rediseño 2026-10 — «Tiendas y en línea» (antes «Configurar en línea»): cómo funciona el
// asistente en cada lugar. La reusa /superadmin/[tid]/tiendas con `tenantId` y sus tiendas.
export async function TiendasView({ tenantId, stores }: { tenantId?: string; stores?: StoreProfile[] }) {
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
      {data && (
        <TiendasTabs
          online={data.online}
          sucursales={data.sucursales}
          tenantId={tenantId}
          paths={[`${base}/marca`, tiendasPath]}
          pagosHref={`${base}/pagos`}
        />
      )}
    </>
  );
}

export function TiendasDesc({ marcaHref }: { marcaHref: string }) {
  return (
    <>
      Cómo funciona tu asistente en cada lugar: qué sabe de tu negocio, horarios y cómo entregas. Lo visual está en{" "}
      <Link href={marcaHref} className="font-semibold text-rd-navy underline hover:text-rd-green">Marca</Link>.
    </>
  );
}
